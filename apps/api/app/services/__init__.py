"""Business-rule layer.

Services are the single validated code path for every operation. Both the REST routers
and the AI tools call these same functions, which is what guarantees that an
AI-originated change cannot bypass a rule a human-originated change must satisfy.

Services must never import from ``app.ai``.
"""
