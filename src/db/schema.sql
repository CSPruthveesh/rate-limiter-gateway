-- PostgreSQL Control-Plane DDL Schema Definition
-- Out-of-Hot-Path Data Storage for Tiers & API Key Metadata

-- Enable UUID pgcrypto extension if available
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Tiers Definition Table
CREATE TABLE IF NOT EXISTS tiers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(50) UNIQUE NOT NULL,
    capacity INT NOT NULL,
    refill_rate FLOAT NOT NULL,
    window_seconds INT NOT NULL DEFAULT 60,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- API Keys Metadata Table
CREATE TABLE IF NOT EXISTS api_keys (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    key_hash VARCHAR(64) UNIQUE NOT NULL,
    owner_name VARCHAR(100) NOT NULL,
    tier_id INT NOT NULL REFERENCES tiers(id) ON DELETE CASCADE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Partial B-Tree Index for Lightning-Fast Active Key Lookups
CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON api_keys(key_hash) WHERE is_active = TRUE;
