"""Profiles, spaces, memberships and invitations (M4 foundation).

Every operation runs in the request transaction of ``app.db.session`` with the caller's
verified identity. The backend checks membership and role explicitly (``access``); row-level
security in schema ``app`` enforces the same rules again underneath.
"""
