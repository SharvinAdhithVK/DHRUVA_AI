# DHRUVA AI — AWS Deployment Guide (Direct Phase)

> **Virtual Phase Rule:** Do NOT provision AWS resources during the virtual phase. Preserve the \$100 AWS credit for the direct phase.

## Target Architecture
- **Compute:** Amazon ECS (Fargate) running `dhruva-backend` and `dhruva-frontend` images from Amazon ECR.
- **Database:** Amazon RDS for PostgreSQL 16 (`DATABASE_URL=postgresql+asyncpg://...`).
- **Cache:** Amazon ElastiCache for Redis 7 (`REDIS_URL=redis://...`).
- **Vector Store / Snapshots:** Amazon EFS mount for `/app/data/chroma_store` + Amazon S3 bucket for versioned knowledge snapshots.
- **Secrets:** AWS Secrets Manager / SSM Parameter Store injected as ECS task environment variables (`SECRET_KEY`, `AZURE_OPENAI_KEY`, etc.).

## Build & Push Commands (Direct Phase)
```bash
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin <ACCOUNT_ID>.dkr.ecr.ap-south-1.amazonaws.com
docker build -t dhruva-backend ./backend
docker build -t dhruva-frontend ./frontend
```
