"""
Mock knowledge base for the Knowledge Retrieval Agent.

In the real system this would be a call into the Qdrant hybrid-search
pipeline from Project 1. For this milestone it's a small in-memory list
with keyword triggers, so the concurrency architecture can be proven
without needing a live vector DB or API key yet.
"""

KB_ARTICLES = [
    {
        "id": "kb-001",
        "title": "Duplicate charge refund policy",
        "keywords": ["charged twice", "duplicate", "double charge", "extra charge"],
        "snippet": "Duplicate subscription charges are fully refundable within 5-7 business days once confirmed. No manager approval needed for amounts under $50.",
    },
    {
        "id": "kb-002",
        "title": "Escalation policy for repeat billing issues",
        "keywords": ["second time", "happened before", "keeps happening", "frustrated"],
        "snippet": "If a billing issue has occurred more than once for the same customer, offer a goodwill credit and flag the account for the billing team to review.",
    },
    {
        "id": "kb-003",
        "title": "Payment method cleanup",
        "keywords": ["payment method", "old card", "two cards", "on file"],
        "snippet": "Multiple active payment methods on an account can cause duplicate billing. Recommend removing the unused payment method after confirming the customer's preferred one.",
    },
]


def find_relevant_articles(text: str) -> list[dict]:
    """Very simple keyword match. Swap this for a real Qdrant hybrid
    search call (dense + BM25 + RRF, as in Project 1) once you're
    ready to connect the real knowledge base."""
    text_lower = text.lower()
    return [
        article
        for article in KB_ARTICLES
        if any(keyword in text_lower for keyword in article["keywords"])
    ]
