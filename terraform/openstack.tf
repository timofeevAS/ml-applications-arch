terraform {
  required_version = ">= 1.11.2"

  backend "local" {}

  required_providers {
    openstack = {
      source  = "terraform-provider-openstack/openstack"
      version = "3.0.0"
    }

    local = {
      source  = "hashicorp/local"
      version = "~> 2.5"
    }
  }
}

# Авторизация через OpenStack RC
provider "openstack" {}

# Получаем существующую сеть
data "openstack_networking_network_v2" "students" {
  name = var.network_name
}

# Получаем существующую подсеть
data "openstack_networking_subnet_v2" "lab" {
  name       = var.subnet_name
  network_id = data.openstack_networking_network_v2.students.id
}

# Получаем существующую группу безопасности
data "openstack_networking_secgroup_v2" "app" {
  name = var.security_group
}

# Получаем образ Ubuntu
data "openstack_images_image_v2" "ubuntu" {
  name        = var.image_name
  most_recent = true
}

# Создаём сетевой порт
resource "openstack_networking_port_v2" "app" {
  name       = "sensor-recovery-lab-port"
  network_id = data.openstack_networking_network_v2.students.id

  security_group_ids = [
    data.openstack_networking_secgroup_v2.app.id
  ]

  fixed_ip {
    subnet_id = data.openstack_networking_subnet_v2.lab.id
  }

  lifecycle {
    postcondition {
      condition = !contains(
        ["192.168.24.233", "192.168.24.177"],
        self.all_fixed_ips[0]
      )

      error_message = "Адрес зарезервирован для действующего стенда."
    }
  }
}

# Создаём виртуальную машину
resource "openstack_compute_instance_v2" "app" {
  name        = "sensor-recovery-lab"
  flavor_name = var.flavor_name
  key_pair    = var.key_pair

  user_data = join("\n", [
    "#cloud-config",
    yamlencode({
      allow_public_ssh_keys = true

      ssh_authorized_keys = [
        trimspace(var.ansible_public_key),
        trimspace(var.jenkins_public_key)
      ]

      ssh_pwauth = false
    })
  ])

  lifecycle {
    ignore_changes = [
      user_data
    ]
  }

  # Создаём загрузочный диск из образа Ubuntu
  block_device {
    uuid                  = data.openstack_images_image_v2.ubuntu.id
    source_type           = "image"
    destination_type      = "volume"
    volume_size           = var.volume_size
    boot_index            = 0
    delete_on_termination = true
  }

  # Подключаем сетевой порт
  network {
    port = openstack_networking_port_v2.app.id
  }
}

# Получаем IP-адрес виртуальной машины
locals {
  ip = openstack_networking_port_v2.app.all_fixed_ips[0]
}

# Формируем inventory для Ansible
resource "local_file" "inventory" {
  filename        = "${path.module}/hosts.ini"
  file_permission = "0600"

  content = <<-INI
    [sensor_recovery]
    lab ansible_host=${local.ip} ansible_user=ubuntu expected_id=${openstack_compute_instance_v2.app.id}
  INI
}

# Выводим IP-адрес
output "server_ip" {
  value = local.ip
}

# Выводим идентификатор виртуальной машины
output "server_id" {
  value = openstack_compute_instance_v2.app.id
}