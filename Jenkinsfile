pipeline {
    agent { label 'sensor-recovery-agent' }

    options {
        skipDefaultCheckout(true)
        disableConcurrentBuilds()
        timeout(time: 30, unit: 'MINUTES')
    }

    triggers {
        pollSCM('H/5 * * * *')
    }

    parameters {
        booleanParam(name: 'DEPLOY', defaultValue: false,
                     description: 'Update the application on 192.168.24.233 after all checks pass')
    }

    stages {
        stage('Check environment') {
            steps {
                sh '''
                    hostname
                    whoami
                    pwd
                    git --version
                    python3 --version
                    curl --version
                '''
            }
        }

        stage('Check Docker') {
            steps {
                sh '''
                    docker version
                    docker compose version
                    docker info --format 'Docker server {{.ServerVersion}}'
                '''
            }
        }

        stage('Git checkout') {
            steps {
                checkout scm
                sh 'git log -1 --oneline'
                script {
                    env.APP_IMAGE_PREFIX = 'sensor-recovery-' + sh(
                        script: 'git rev-parse HEAD', returnStdout: true
                    ).trim()
                }
            }
        }

        stage('Lint') {
            steps {
                sh '''
                    python3 -m venv --clear .venv-backend
                    .venv-backend/bin/python -m pip install ruff==0.17.8
                    .venv-backend/bin/ruff check general backend
                '''
            }
        }

        stage('Unit tests') {
            steps {
                sh '''
                    .venv-backend/bin/python -m pip install -r backend/requirements-runtime.txt pytest==9.0.2 httpx==0.28.1
                    .venv-backend/bin/python -m pytest -q general/tests
                    (cd backend && ../.venv-backend/bin/python -m pytest -q tests)

                    python3 -m venv --clear .venv-ingestion
                    .venv-ingestion/bin/python -m pip install -r ingestion/requirements-runtime.txt pytest==9.0.3
                    (cd ingestion && ../.venv-ingestion/bin/python -m pytest -q -m "not external" tests)
                '''
            }
        }

        stage('Build images') {
            steps {
                sh 'docker compose -f docker-compose.app.yml build backend ingestion consumer'
            }
        }

        stage('Smoke tests') {
            steps {
                sh './deploy/check.sh'
            }
        }

        stage('Deploy') {
            when { expression { params.DEPLOY } }
            steps {
                sh './deploy/release.sh'
            }
        }
    }
}
