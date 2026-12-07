PRAGMA foreign_keys = ON;

-- Deterministic, versioned seed of the canonical `applicant_types` reference
-- table. Idempotent (INSERT OR IGNORE) so it is safe to re-apply during
-- migrations, local bootstrap, CI, and idempotent test setups. Seeded codes
-- match the code-level enum registry in
-- `dotacni_majak_ingestion.reference` (REFERENCE_DATA_VERSION 1.0.0) and are
-- asserted to stay in sync by `tests/python/test_reference_seed.py`.
--
-- Provenance: this migration is the immutable record of the reference seed
-- data for issue #227 ("M1 · Reference seed data a enum registry"). Parent
-- rows are inserted before children so the foreign-key constraint
-- `applicant_types.parent_id -> applicant_types(id)` holds within the
-- single statement. INSERT OR IGNORE additionally fail-closed on any
-- ordering slip (orphaned child rows are skipped, never written).

INSERT OR IGNORE INTO applicant_types(id, code, name_cs, parent_id, active, sort_order) VALUES
  ('applicant-type:individual','INDIVIDUAL','Fyzická osoba (osobní záměr)',NULL,1,0),
  ('applicant-type:legal-entity','LEGAL_ENTITY','Právnická osoba',NULL,1,10),
  ('applicant-type:public','PUBLIC','Veřejná instituce (stát, kraj, obec, škola)','applicant-type:legal-entity',1,15),
  ('applicant-type:nonprofit','NONPROFIT','Nezisková organizace (spolek, fond, nadace)','applicant-type:legal-entity',1,20),
  ('applicant-type:for-profit','FOR_PROFIT','Komerční firma / podnikatel','applicant-type:legal-entity',1,80),
  ('applicant-type:municipality','MUNICIPALITY','Obec / město','applicant-type:public',1,20),
  ('applicant-type:region','REGION','Kraj','applicant-type:public',1,25),
  ('applicant-type:ministry','MINISTRY','Ministerstvo / státní úřad','applicant-type:public',1,30),
  ('applicant-type:university','UNIVERSITY','Vysoká škola / univerzita','applicant-type:public',1,40),
  ('applicant-type:school','SCHOOL','Základní / střední škola','applicant-type:public',1,50),
  ('applicant-type:research-org','RESEARCH_ORG','Výzkumná organizace / ústav','applicant-type:public',1,60),
  ('applicant-type:healthcare','HEALTHCARE','Zdravotnické zařízení / nemocnice','applicant-type:public',1,70),
  ('applicant-type:foundation','FOUNDATION','Nadace','applicant-type:nonprofit',1,25),
  ('applicant-type:sports-club','SPORTS_CLUB','Sportovní klub / spolek','applicant-type:nonprofit',1,30);
