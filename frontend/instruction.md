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

Запустить backend:

```bash
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

3. Запустить frontend
   
В отдельном терминале:

3.1 Для запуска frontend нужен Node.j

Проверить, установлен ли Node.js:

```node -v```

```npm -v```

Если команды не находятся, на Windows можно установить Node.js LTS через winget:

```winget install OpenJS.NodeJS.LTS```


3.2 Запуск 
```bash
cd frontend
npm install
npm run dev
```
