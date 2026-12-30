"""First-party authentication (transition phase T3).

B1 provides the primitives only: token and key derivation (``crypto``), email
normalisation (``emails``), the password policy and Argon2id hashing (``passwords``), the
breached-password range check (``breach``) and database rate limits (``rate_limit``).
"""
