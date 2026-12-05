pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
    }

    parameters {
        booleanParam(
            name: 'APPLY_MIGRATIONS',
            defaultValue: false,
            description: 'Apply Alembic migrations to the configured database. Requires Jenkins credential planbuddy-database-url.'
        )
    }

    stages {
        stage('Install dependencies') {
            steps {
                script {
                    if (isUnix()) {
                        sh 'python3 -m venv .venv'
                        sh '.venv/bin/python -m pip install --upgrade pip'
                        sh '.venv/bin/python -m pip install -r requirements.txt'
                    } else {
                        bat 'if not exist .venv\\Scripts\\python.exe python -m venv .venv'
                        bat '.venv\\Scripts\\python.exe -m pip install --upgrade pip'
                        bat '.venv\\Scripts\\python.exe -m pip install -r requirements.txt'
                    }
                }
            }
        }

        stage('Check Python syntax') {
            steps {
                script {
                    if (isUnix()) {
                        sh '.venv/bin/python -m compileall -q app migrations'
                    } else {
                        bat '.venv\\Scripts\\python.exe -m compileall -q app migrations'
                    }
                }
            }
        }

        stage('Apply database migrations') {
            when {
                expression { params.APPLY_MIGRATIONS }
            }
            steps {
                withCredentials([string(credentialsId: 'planbuddy-database-url', variable: 'DATABASE_URL')]) {
                    script {
                        if (isUnix()) {
                            sh '.venv/bin/alembic upgrade head'
                        } else {
                            bat '.venv\\Scripts\\alembic.exe upgrade head'
                        }
                    }
                }
            }
        }
    }
}
