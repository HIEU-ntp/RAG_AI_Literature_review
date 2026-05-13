terraform {
  required_version = ">= 1.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
  backend "local" {
    path = "terraform.tfstate"
  }
}

variable "project_id" {
  description = "GCP Project ID"
  type        = string
}

variable "region" {
  description = "GCP Region"
  type        = string
  default     = "asia-southeast1"
}

variable "database_password" {
  description = "Cloud SQL password"
  type        = string
  sensitive   = true
}

# Enable APIs
resource "google_project_service" "run_api" {
  service = "run.googleapis.com"
}

resource "google_project_service" "cloudsql_api" {
  service = "cloudsql.googleapis.com"
}

resource "google_project_service" "artifact_api" {
  service = "artifactregistry.googleapis.com"
}

resource "google_project_service" "firebase_api" {
  service = "firebase.googleapis.com"
}

# Cloud SQL Database
resource "google_sql_database_instance" "research_rag" {
  name             = "research-rag-db"
  region           = var.region
  database_version = "POSTGRES_15"
  settings {
    tier = "db-f1-micro"
    ip_configuration {
      ipv4_enabled = false
      private_network = google_compute_network.research_rag.id
    }
  }
}

resource "google_sql_database" "research_rag" {
  name     = "research_rag"
  instance = google_sql_database_instance.research_rag.name
}

resource "google_sql_user" "research_rag" {
  name     = "research"
  instance = google_sql_database_instance.research_rag.name
  password = var.database_password
}

# VPC Network for private Cloud SQL
resource "google_compute_network" "research_rag" {
  name                    = "research-rag-vpc"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "research_rag" {
  name          = "research-rag-subnet"
  region        = var.region
  network       = google_compute_network.research_rag.id
  ip_cidr_range = "10.0.0.0/24"
}

# Serverless VPC Access Connector for Cloud Run to access Cloud SQL
resource "google_vpc_access_connector" "research_rag" {
  name          = "research-rag-vpc-connector"
  region        = var.region
  network       = google_compute_network.research_rag.id
  subnets {
    name = google_compute_subnetwork.research_rag.name
  }
  ip_cidr_range = "10.8.0.0/28"
}

# Service Account
resource "google_service_account" "research_rag" {
  account_id   = "research-rag"
  display_name = "Research RAG Service Account"
}

# Cloud Run Service
resource "google_cloud_run_service" "research_rag_api" {
  name     = "research-rag-api"
  location = var.region

  template {
    spec {
      containers {
        image = "asia-southeast1-docker.pkg.dev/${var.project_id}/cloud-run-repo/research-rag-api:latest"
        env {
          name  = "DATABASE_URL"
          value = "postgresql+pg800g://research:${var.database_password}@/${google_sql_database.research_rag.name}?unix_sock=/cloudsql/${var.project_id}:${var.region}:${google_sql_database_instance.research_rag.name}/.s.PGSQL.5432"
        }
        env {
          name  = "QDRANT_URL"
          value = "https://your-qdrant-cloud-url"
        }
        env {
          name  = "QDRANT_API_KEY"
          value = "your-qdrant-api-key"
        }
        resources {
          limits = {
            cpu    = "2"
            memory = "2Gi"
          }
        }
      }
      service_account_name = google_service_account.research_rag.email
    }
  }

  traffic {
    percent         = 100
    latest_revision = true
  }
}

# IAM - Allow unauthenticated access
data "google_iam_policy" "noauth" {
  binding {
    role = "roles/run.invoker"
    members = ["allUsers"]
  }
}

resource "google_cloud_run_service_iam_policy" "noauth" {
  location    = google_cloud_run_service.research_rag_api.location
  project     = var.project_id
  service     = google_cloud_run_service.research_rag_api.name
  policy_data = data.google_iam_policy.noauth.policy_data
}

# Firebase Hosting Site
resource "firebase_hosting_site" "research_rag" {
  site_id = "research-rag-app"
}