Инструкция по локальному запуску:

0. Скопировать последнюю версию main в папку на своем ПК

1. Запустить базу данных через Docker контейнер

```bash
docker compose up -d
```
Проверить подключение к БД:

```bash
docker exec -it timescaledb psql -U user -d tsdb
```

2. Запустить backend

В отдельном терминале:

```bash
cd backend
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

macOS/Linux:

```bash
source .venv/bin/activate
```

Установить зависимости:

```bash
pip install -r requirements.txt
```

3. Следуем инструкциям из основного README.md

Собираем frontend:

```bash
cd frontend
npm install
npm run build
```

Запустить backend:

```bash
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Наш сайт запущен.
