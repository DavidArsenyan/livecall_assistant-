"""
CRM MCP Server
----------------
This is a REAL MCP server — its own process, speaking the actual MCP
protocol over stdio, with its own tool manifest. It is not a Python
function the agent imports; the Next-Best-Action agent will connect
to this as an MCP CLIENT, the same way it would connect to a real
Salesforce/Zendesk MCP server in production.

Backed by an in-memory mock "database" of one customer, matching the
sample call transcript, so the Next-Best-Action agent has real
account context to ground its suggestions in.

Run standalone to test: python mcp_servers/crm_server.py
(it will just sit waiting for a client to connect over stdio)
"""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("crm-server")

# Mock CRM data. In a real system this would be a database call.
_CUSTOMERS = {
    "cust-001": {
        "name": "Jordan Reyes",
        "plan": "Pro Monthly",
        "account_tenure_months": 14,
        "billing_issues_last_90_days": 2,
        "payment_methods_on_file": 2,
        "prior_escalations": 1,
        "lifetime_value": "$1,140",
    }
}


@mcp.tool()
def get_customer_account(customer_id: str) -> dict:
    """
    Look up a customer's account record: plan, tenure, recent billing
    issues, and prior escalations. Use this to ground next-best-action
    suggestions in the customer's actual history rather than the
    current call alone.
    """
    return _CUSTOMERS.get(customer_id, {"error": f"No customer found with id {customer_id}"})


if __name__ == "__main__":
    mcp.run(transport="stdio")