-- Migration 009: Ensure trust_scores.analysis exists
-- Fixes PostgreSQL 42703 ("record \"score_row\" has no field \"analysis\"") in get_public_passport()
-- and silent trust_scores insert failures when trust_scores was created without the analysis column.

ALTER TABLE public.trust_scores
    ADD COLUMN IF NOT EXISTS analysis JSONB NOT NULL DEFAULT '{}'::JSONB;
