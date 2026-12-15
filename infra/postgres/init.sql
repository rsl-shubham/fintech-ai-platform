-- Enable pgvector and pgcrypto extensions from Day 1 so Phase 2 RAG works without DB migrations.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Domain schemas for the 4 Java microservices
CREATE SCHEMA IF NOT EXISTS payment;
CREATE SCHEMA IF NOT EXISTS ledger;
CREATE SCHEMA IF NOT EXISTS clearing;
CREATE SCHEMA IF NOT EXISTS compliance;

-- Phase 2 schemas for AI SRE RAG and episodic memory / audit logs
CREATE SCHEMA IF NOT EXISTS rag;
CREATE SCHEMA IF NOT EXISTS audit;

-- Least-privilege read-only role for Phase 2 AI SRE Investigator & Knowledge agents
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sre_readonly') THEN
        CREATE ROLE sre_readonly WITH LOGIN PASSWORD 'sre_readonly_pass';
    END IF;
END
$$;

GRANT pg_read_all_stats TO sre_readonly;
GRANT USAGE ON SCHEMA payment, ledger, clearing, compliance, rag, audit TO sre_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA payment, ledger, clearing, compliance, rag, audit TO sre_readonly;

ALTER DEFAULT PRIVILEGES IN SCHEMA payment GRANT SELECT ON TABLES TO sre_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA ledger GRANT SELECT ON TABLES TO sre_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA clearing GRANT SELECT ON TABLES TO sre_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA compliance GRANT SELECT ON TABLES TO sre_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA rag GRANT SELECT ON TABLES TO sre_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA audit GRANT SELECT ON TABLES TO sre_readonly;
