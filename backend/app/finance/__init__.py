"""Core finance (M5): the currency gate and wallets. Routes are in ``app.api.wallets``.

Authorisation is the space membership check of ``app.spaces.access``; every creation of a
monetary object passes ``app.finance.currency`` first.
"""
