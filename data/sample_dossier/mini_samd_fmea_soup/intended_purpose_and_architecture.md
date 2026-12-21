# CardioTriage AI SaMD — Intended Purpose & Software Architecture

## Intended Purpose (MDR Article 2(12))
CardioTriage AI is Class IIa medical device software (EU MDR Annex VIII Rule 11, MDCG 2019-11) intended to analyze 12-lead ECG recordings in adult patients to assist cardiologists in triaging atrial fibrillation. Basic UDI-DI: 4049999CARDIO017K. PRRC (Article 15): Appointed.

## Architecture & Traceability
- SRS-001 mitigates HAZ-001 and is verified by TEST-001.
- SRS-002 mitigates HAZ-002 (verification protocol pending).
- SRS-004 mitigates HAZ-004 and is verified by TEST-004.

## Documented SOUP Inventory (IEC 62304 Cl. 5.3.3)
- fastapi (0.115.0) — REST API layer
- pydantic (2.9.2) — input schema validation
- cryptography (43.0.1) — TLS 1.3 & AES-256 encryption
