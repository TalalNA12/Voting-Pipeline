pipeline {
    agent any

    // Stage 1c: Automatically trigger pipeline execution via GitHub Webhooks
    triggers {
        githubPush()
    }

    parameters {
        string(
            name: 'DOCKERHUB_USER',
            defaultValue: 'talalna12',
            description: 'DockerHub username where microservice images will be pushed and pulled from'
        )
        string(
            name: 'APP_VERSION',
            defaultValue: 'v1.0',
            description: 'Release version label injected into microservices (e.g. v1.0, v2.0)'
        )
        booleanParam(
            name: 'RUN_K8S_RESILIENCE_DEMOS',
            defaultValue: true,
            description: 'Run automated Fault Tolerance (pod kill) and Rolling Update checks in Stage 6'
        )
        booleanParam(
            name: 'RUN_LOCUST_EVALUATION',
            defaultValue: true,
            description: 'Run Locust normal/high workload & before-vs-after HPA evaluation in Stage 7'
        )
        string(
            name: 'CLEANUP_DELAY_SECONDS',
            defaultValue: '180',
            description: 'Delay (seconds) in Stage 8 before tearing down Docker & Kubernetes resources'
        )
        booleanParam(
            name: 'SKIP_CLEANUP',
            defaultValue: false,
            description: 'Keep K8s app & Prometheus/Grafana running after build (useful while capturing extra screenshots)'
        )
    }

    environment {
        IMAGE_TAG        = "${params.APP_VERSION}-${env.BUILD_NUMBER}"
        VOTE_IMAGE       = "${params.DOCKERHUB_USER}/voting-vote-service:${IMAGE_TAG}"
        RESULTS_IMAGE    = "${params.DOCKERHUB_USER}/voting-results-service:${IMAGE_TAG}"
        FRONTEND_IMAGE   = "${params.DOCKERHUB_USER}/voting-frontend-service:${IMAGE_TAG}"
        KUBECONFIG       = "/var/lib/jenkins/.kube/config"
    }

    options {
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '10'))
    }

    stages {
        // =========================================================================
        // STAGE 1: Code Fetch Stage [3 Marks]
        // =========================================================================
        stage('1. Code Fetch') {
            steps {
                echo '=== Stage 1: Fetching microservices source code from GitHub ==='
                checkout scm
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    echo "--------------------------------------------------"
                    echo "Repository URL  : $(git config --get remote.origin.url || echo 'N/A')"
                    echo "Current Branch  : ${GIT_BRANCH:-$(git name-rev --name-only HEAD)}"
                    echo "Commit SHA      : $(git rev-parse --short HEAD)"
                    echo "Commit Author   : $(git log -1 --pretty=format:'%an <%ae>')"
                    echo "Commit Message  : $(git log -1 --pretty=format:'%s')"
                    echo "Checkout Status : SUCCESS"
                    git status --short
                    echo "--------------------------------------------------"
                '''
            }
        }

        // =========================================================================
        // STAGE 2: Code Build Stage (using Docker as the build agent) [3 Marks]
        // =========================================================================
        stage('2. Code Build') {
            steps {
                echo '=== Stage 2: Building individual microservices inside Docker build agent ==='
                script {
                    docker.image('python:3.11-slim').inside('-e HOME=/tmp -e PIP_CACHE_DIR=/tmp/.pip-cache') {
                        sh '''#!/usr/bin/env bash
                            set -euo pipefail
                            for svc in vote-service results-service frontend-service; do
                                echo ">>> [BUILD] Resolving dependencies & compiling ${svc}..."
                                python -m venv "/tmp/venv-${svc}"
                                "/tmp/venv-${svc}/bin/pip" install --no-cache-dir --upgrade pip
                                "/tmp/venv-${svc}/bin/pip" install --no-cache-dir -r "services/${svc}/requirements.txt"
                                "/tmp/venv-${svc}/bin/python" -m compileall -q "services/${svc}"
                                echo ">>> [BUILD] ${svc} built successfully!"
                            done
                        '''
                    }
                }
            }
        }

        // =========================================================================
        // STAGE 3: Code Unit Testing Stage (pytest + Jenkins JUnit report) [4 Marks]
        // =========================================================================
        stage('3. Code Unit Testing') {
            steps {
                echo '=== Stage 3: Running automated pytest unit tests for each microservice ==='
                script {
                    docker.image('python:3.11-slim').inside('-e HOME=/tmp -e PIP_CACHE_DIR=/tmp/.pip-cache') {
                        sh '''#!/usr/bin/env bash
                            set -euo pipefail
                            mkdir -p test-results
                            for svc in vote-service results-service frontend-service; do
                                echo ">>> [UNIT TEST] Testing ${svc}..."
                                python -m venv "/tmp/test-venv-${svc}"
                                "/tmp/test-venv-${svc}/bin/pip" install --no-cache-dir -q -r "services/${svc}/requirements.txt"
                                "/tmp/test-venv-${svc}/bin/pytest" -v \
                                    "services/${svc}/tests" \
                                    --junitxml="test-results/${svc}-unit.xml"
                            done
                        '''
                    }
                }
            }
            post {
                always {
                    junit allowEmptyResults: false, testResults: 'test-results/*-unit.xml'
                }
            }
        }

        // =========================================================================
        // STAGE 4: Docker Image Creation & DockerHub Push Stage [4 Marks]
        // =========================================================================
        stage('4. Docker Image Creation') {
            steps {
                echo '=== Stage 4: Building, tagging, and pushing microservice Docker images ==='
                script {
                    if (params.DOCKERHUB_USER == 'REPLACE_WITH_DOCKERHUB_USER') {
                        error('Please set the DOCKERHUB_USER build parameter to your DockerHub username!')
                    }
                    sh '''#!/usr/bin/env bash
                        set -euo pipefail
                        docker build --build-arg APP_VERSION="${APP_VERSION}" \
                            -t "${VOTE_IMAGE}" \
                            -t "${DOCKERHUB_USER}/voting-vote-service:latest" \
                            services/vote-service

                        docker build --build-arg APP_VERSION="${APP_VERSION}" \
                            -t "${RESULTS_IMAGE}" \
                            -t "${DOCKERHUB_USER}/voting-results-service:latest" \
                            services/results-service

                        docker build --build-arg APP_VERSION="${APP_VERSION}" \
                            -t "${FRONTEND_IMAGE}" \
                            -t "${DOCKERHUB_USER}/voting-frontend-service:latest" \
                            services/frontend-service

                        docker images | grep "voting-"
                    '''

                    withCredentials([usernamePassword(
                        credentialsId: 'dockerhub-credentials',
                        usernameVariable: 'DH_USER',
                        passwordVariable: 'DH_PASS'
                    )]) {
                        sh '''#!/usr/bin/env bash
                            set -euo pipefail
                            echo "${DH_PASS}" | docker login -u "${DH_USER}" --password-stdin
                            docker push "${VOTE_IMAGE}"
                            docker push "${DOCKERHUB_USER}/voting-vote-service:latest"
                            docker push "${RESULTS_IMAGE}"
                            docker push "${DOCKERHUB_USER}/voting-results-service:latest"
                            docker push "${FRONTEND_IMAGE}"
                            docker push "${DOCKERHUB_USER}/voting-frontend-service:latest"
                            docker logout
                        '''
                    }
                }
            }
        }

        // =========================================================================
        // STAGE 5: Functional Testing Stage (Selenium WebDriver) [6 Marks]
        // =========================================================================
        stage('5. Functional Testing (Selenium)') {
            steps {
                echo '=== Stage 5: Running Selenium WebDriver functional tests against live stack ==='
                script {
                    try {
                        sh '''#!/usr/bin/env bash
                            set -euo pipefail
                            mkdir -p functional-reports/screenshots
                            docker compose -f docker-compose.test.yml down -v --remove-orphans || true
                            docker compose -f docker-compose.test.yml up -d
                        '''

                        // Execute pytest + Selenium inside Python container on the same Docker network
                        docker.image('python:3.11-slim').inside('--network voting-test-net -e HOME=/tmp -e PIP_CACHE_DIR=/tmp/.pip-cache') {
                            sh '''#!/usr/bin/env bash
                                set -euo pipefail
                                python -m venv /tmp/selenium-venv
                                /tmp/selenium-venv/bin/pip install --no-cache-dir -q -r tests/functional/requirements.txt
                                APP_URL="http://frontend-service:5000" \
                                SELENIUM_REMOTE_URL="http://selenium-chrome:4444/wd/hub" \
                                SCREENSHOT_DIR="functional-reports/screenshots" \
                                /tmp/selenium-venv/bin/pytest -v tests/functional/ \
                                    --junitxml="functional-reports/selenium-junit.xml" \
                                    --html="functional-reports/selenium-report.html" \
                                    --self-contained-html
                            '''
                        }
                    } finally {
                        sh 'docker compose -f docker-compose.test.yml down -v --remove-orphans || true'
                    }
                }
            }
            post {
                always {
                    junit allowEmptyResults: true, testResults: 'functional-reports/selenium-junit.xml'
                    archiveArtifacts artifacts: 'functional-reports/**/*', allowEmptyArchive: true
                }
            }
        }

        // =========================================================================
        // STAGE 6: Kubernetes Deployment Stage (Minikube + PV/PVC + HPA) [15 Marks]
        // =========================================================================
        stage('6. Kubernetes Deployment') {
            steps {
                echo '=== Stage 6: Deploying microservices, PV/PVC, Services, and HPA to Minikube ==='
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    kubectl cluster-info
                    mkdir -p build/k8s-rendered
                    cp k8s/base/*.yaml build/k8s-rendered/

                    sed -i "s|__DOCKERHUB_USER__|${DOCKERHUB_USER}|g" build/k8s-rendered/*.yaml
                    sed -i "s|__IMAGE_TAG__|${IMAGE_TAG}|g" build/k8s-rendered/*.yaml
                    sed -i "s|__APP_VERSION__|${APP_VERSION}|g" build/k8s-rendered/*.yaml

                    kubectl apply -f build/k8s-rendered/namespace.yaml
                    kubectl apply -f build/k8s-rendered/configmap-secret.yaml
                    kubectl apply -f build/k8s-rendered/postgres-storage.yaml
                    kubectl apply -f build/k8s-rendered/postgres-deployment.yaml
                    kubectl rollout status deployment/postgres -n voting-app --timeout=180s

                    kubectl apply -f build/k8s-rendered/vote-service.yaml
                    kubectl apply -f build/k8s-rendered/results-service.yaml
                    kubectl apply -f build/k8s-rendered/frontend-service.yaml
                    kubectl apply -f build/k8s-rendered/vote-service-hpa.yaml

                    kubectl rollout status deployment/vote-service -n voting-app --timeout=180s
                    kubectl rollout status deployment/results-service -n voting-app --timeout=180s
                    kubectl rollout status deployment/frontend-service -n voting-app --timeout=180s

                    echo "--- Deployed Kubernetes Resources ---"
                    kubectl get pv,pvc,deployments,services,pods,hpa -n voting-app

                    MINIKUBE_IP=$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
                    echo "Verifying application endpoint: http://${MINIKUBE_IP}:30080/api/status"
                    for i in $(seq 1 20); do
                        if curl -sf "http://${MINIKUBE_IP}:30080/api/status" | grep -Eq '"healthy":[[:space:]]*true'; then
                            echo "Application cluster is HEALTHY!"
                            break
                        fi
                        sleep 3
                    done
                    curl -sf "http://${MINIKUBE_IP}:30080/api/status"
                    echo ""
                '''

                script {
                    if (params.RUN_K8S_RESILIENCE_DEMOS) {
                        sh '''#!/usr/bin/env bash
                            set -euo pipefail
                            chmod +x scripts/*.sh
                            export MINIKUBE_IP=$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
                            echo ">>> Running Stage 6c: Fault Tolerance & Pod Recovery Verification..."
                            bash scripts/demo_fault_tolerance.sh
                            echo ">>> Running Stage 6d: Zero-Downtime Rolling Update Verification..."
                            NEW_VERSION="${APP_VERSION}-rollout" bash scripts/demo_rolling_update.sh
                        '''
                    }
                }
            }
        }

        // =========================================================================
        // STAGE 7: Prometheus & Grafana Monitoring + Load Evaluation [12 Marks]
        // =========================================================================
        stage('7. Prometheus & Grafana Monitoring') {
            steps {
                echo '=== Stage 7: Deploying Prometheus, kube-state-metrics, and Grafana ==='
                sh '''#!/usr/bin/env bash
                    set -euo pipefail
                    kubectl apply -f k8s/monitoring/namespace.yaml
                    kubectl apply -f k8s/monitoring/kube-state-metrics.yaml
                    kubectl apply -f k8s/monitoring/prometheus-rbac.yaml
                    kubectl apply -f k8s/monitoring/prometheus-config.yaml
                    kubectl apply -f k8s/monitoring/prometheus-deployment.yaml
                    kubectl apply -f k8s/monitoring/grafana-datasources.yaml
                    kubectl apply -f k8s/monitoring/grafana-dashboard-provider.yaml
                    kubectl apply -f k8s/monitoring/grafana-dashboard-json.yaml
                    kubectl apply -f k8s/monitoring/grafana-deployment.yaml

                    kubectl rollout status deployment/kube-state-metrics -n monitoring --timeout=180s
                    kubectl rollout status deployment/prometheus -n monitoring --timeout=180s
                    kubectl rollout status deployment/grafana -n monitoring --timeout=180s

                    MINIKUBE_IP=$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
                    echo "================================================================"
                    echo " LIVE SERVICES READY:"
                    echo "   Voting Web App : http://${MINIKUBE_IP}:30080"
                    echo "   Prometheus UI  : http://${MINIKUBE_IP}:30090"
                    echo "   Grafana UI     : http://${MINIKUBE_IP}:30300  (admin / admin123)"
                    echo "================================================================"
                    kubectl get pods,svc -n monitoring
                '''

                script {
                    if (params.RUN_LOCUST_EVALUATION) {
                        sh '''#!/usr/bin/env bash
                            set -euo pipefail
                            chmod +x scripts/*.sh
                            export MINIKUBE_IP=$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
                            bash scripts/run_load_evaluation.sh
                        '''
                    }
                }
            }
            post {
                always {
                    archiveArtifacts artifacts: 'load-reports/**/*', allowEmptyArchive: true
                }
            }
        }

        // =========================================================================
        // STAGE 8: Cleanup Stage [3 Marks]
        // =========================================================================
        stage('8. Cleanup') {
            steps {
                script {
                    if (params.SKIP_CLEANUP) {
                        echo 'SKIP_CLEANUP=true -> Keeping Kubernetes deployments & monitoring active for inspection.'
                    } else {
                        echo "=== Stage 8a: Waiting ${params.CLEANUP_DELAY_SECONDS}s before cleanup for verification ==="
                        sleep(time: params.CLEANUP_DELAY_SECONDS.toInteger(), unit: 'SECONDS')

                        echo '=== Stage 8b & 8c: Removing Kubernetes resources, monitoring stack, and local Docker artifacts ==='
                        sh '''#!/usr/bin/env bash
                            set +e
                            # Remove Kubernetes application resources (Deployments, Services, HPA, PVC, PV)
                            kubectl delete -f k8s/base/ --ignore-not-found=true
                            kubectl delete namespace voting-app --ignore-not-found=true --timeout=120s
                            kubectl delete pv postgres-pv --ignore-not-found=true

                            # Remove Prometheus, Grafana, and kube-state-metrics
                            kubectl delete -f k8s/monitoring/ --ignore-not-found=true
                            kubectl delete namespace monitoring --ignore-not-found=true --timeout=120s
                            kubectl delete clusterrole prometheus kube-state-metrics --ignore-not-found=true
                            kubectl delete clusterrolebinding prometheus kube-state-metrics --ignore-not-found=true

                            # Stop/remove any leftover project Docker containers & delete local application images
                            docker compose -f docker-compose.test.yml down -v --remove-orphans 2>/dev/null || true
                            docker ps -a --filter "name=voting-" -q | xargs -r docker rm -f
                            docker rmi -f "${VOTE_IMAGE}" "${DOCKERHUB_USER}/voting-vote-service:latest" 2>/dev/null || true
                            docker rmi -f "${RESULTS_IMAGE}" "${DOCKERHUB_USER}/voting-results-service:latest" 2>/dev/null || true
                            docker rmi -f "${FRONTEND_IMAGE}" "${DOCKERHUB_USER}/voting-frontend-service:latest" 2>/dev/null || true
                            docker image prune -f

                            echo "Cleanup completed successfully!"
                        '''
                    }
                }
            }
        }
    }

    post {
        success {
            echo "Pipeline SUCCEEDED for build #${env.BUILD_NUMBER} (${IMAGE_TAG})!"
        }
        failure {
            echo "Pipeline FAILED at build #${env.BUILD_NUMBER}. Subsequent stages were halted."
        }
    }
}
