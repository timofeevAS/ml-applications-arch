#!/usr/bin/env python3
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]

# Имена сервисов и параметры БД соответствуют текущему docker-compose.yml.
DB_SERVICE = "timescaledb"
DB_NAME = "tsdb"
DB_USER = "user"

# Эти директории запускаются как отдельные локальные Python-проекты.
PROJECTS = [
    ROOT_DIR / "recovery-consumer",
    ROOT_DIR / "ingestion",
]


def run(command: list[str], *, cwd: Path = ROOT_DIR, input_data: bytes | None = None) -> None:
    """Выполнить команду и остановить пайплайн, если она упала."""
    print(f"\n$ {' '.join(command)}")
    subprocess.run(command, cwd=cwd, input=input_data, check=True)


def wait_for_db() -> None:
    """Дождаться, пока Postgres/TimescaleDB начнёт принимать подключения."""
    print("\nЖду готовности TimescaleDB...")

    for _ in range(60):
        result = subprocess.run(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                DB_SERVICE,
                "pg_isready",
                "-U",
                DB_USER,
                "-d",
                DB_NAME,
            ],
            cwd=ROOT_DIR,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )

        if result.returncode == 0:
            print("TimescaleDB готова.")
            return

        time.sleep(2)

    raise RuntimeError("TimescaleDB не стала готовой за 120 секунд.")


def apply_db_schema() -> None:
    """Накатить все SQL-файлы из db/*.sql в алфавитном порядке."""
    sql_files = sorted((ROOT_DIR / "db").glob("*.sql"))
    if not sql_files:
        print("\nSQL-файлы в db/*.sql не найдены, пропускаю схему.")
        return

    for sql_file in sql_files:
        print(f"\nНакатываю схему из {sql_file.relative_to(ROOT_DIR)}")
        run(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                DB_SERVICE,
                "psql",
                "-U",
                DB_USER,
                "-d",
                DB_NAME,
                "-v",
                "ON_ERROR_STOP=1",
            ],
            input_data=sql_file.read_bytes(),
        )


def venv_python(project_dir: Path) -> Path:
    """Вернуть путь до python внутри venv для текущей ОС."""
    if sys.platform == "win32":
        return project_dir / ".venv" / "Scripts" / "python.exe"

    return project_dir / ".venv" / "bin" / "python"


def prepare_project(project_dir: Path) -> Path:
    """Создать venv при необходимости и установить зависимости проекта."""
    python_bin = venv_python(project_dir)

    if not python_bin.exists():
        print(f"\nСоздаю virtualenv: {project_dir.relative_to(ROOT_DIR)}/.venv")
        run([sys.executable, "-m", "venv", ".venv"], cwd=project_dir)
    else:
        print(f"\nVirtualenv уже есть: {project_dir.relative_to(ROOT_DIR)}/.venv")

    requirements = project_dir / "requirements.txt"
    if requirements.exists():
        print(f"Устанавливаю зависимости: {requirements.relative_to(ROOT_DIR)}")
        run([str(python_bin), "-m", "pip", "install", "-r", "requirements.txt"], cwd=project_dir)
    else:
        print(f"requirements.txt не найден в {project_dir.relative_to(ROOT_DIR)}, пропускаю pip install.")

    return python_bin


def print_run_instructions(python_by_project: dict[Path, Path]) -> None:
    """Напечатать команды, которые нужно выполнить руками в отдельных терминалах."""
    print("\nОкружение подготовлено.")
    print("Теперь открой два отдельных терминала и выполни команды:\n")

    for project_dir, python_bin in python_by_project.items():
        relative_project = project_dir.relative_to(ROOT_DIR)
        relative_python = python_bin.relative_to(project_dir)
        print(f"# Терминал: {relative_project}")
        print(f"cd {project_dir}")
        print(f"{relative_python} main.py")
        print()


def main() -> int:
    if not shutil.which("docker"):
        raise RuntimeError("docker не найден в PATH")

    run(["docker", "compose", "up", "-d"])
    wait_for_db()
    apply_db_schema()

    python_by_project = {}
    for project_dir in PROJECTS:
        python_by_project[project_dir] = prepare_project(project_dir)

    print_run_instructions(python_by_project)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
