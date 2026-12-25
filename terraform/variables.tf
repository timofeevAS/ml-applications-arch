variable "network_name" {
  type    = string
  default = "student-net"
}

variable "subnet_name" {
  type    = string
  default = "student-subnet-1"
}

variable "image_name" {
  type    = string
  default = "ubuntu-24.04"
}

variable "flavor_name" {
  type    = string
  default = "m1.xlarge"
}

variable "key_pair" {
  type    = string
  default = "soperator-openstack"
}

variable "ansible_public_key" {
  description = "Public SSH key for Ansible"
  type        = string
  sensitive   = true
}

variable "jenkins_public_key" {
  description = "Public SSH key for Jenkins Agent"
  type        = string
  sensitive   = true
}

variable "security_group" {
  type    = string
  default = "ssh-wide"
}

variable "volume_size" {
  type        = number
  default     = 30
  description = "Размер загрузочного диска в ГиБ"
}