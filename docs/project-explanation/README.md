# Project walkthrough: from business problem to incident response

This numbered guide is designed to be read in order by people who are new to the project. It tells the story of both the fintech product and the AI SRE solution that helps operate it.

## Reading order

1. [The problem and the whole platform](01-problem-and-platform.md)
2. [A payment from request to bank clearing](02-payment-to-clearing.md)
3. [Infrastructure, events, and observability](03-infrastructure-and-observability.md)
4. [The Investigator Agent: what is happening now?](04-investigator-agent.md)
5. [The Knowledge Agent: what have we learned before?](05-knowledge-agent.md)
6. [The Boss Agent: connecting evidence, advice, and people](06-boss-agent.md)
7. [Putting it together: a complete incident walkthrough](07-complete-incident-walkthrough.md)

Existing deeper reference documentation remains in [`../README.md`](../README.md). This guide focuses on the story, design reasons, and the path through the code.

## One-minute summary

The platform simulates a payment business using three Spring Boot services: payment intake, accounting, and bank clearing. PostgreSQL stores durable business records; Redis helps prevent duplicate payment requests; Kafka carries events between services. Prometheus and Loki collect operational signals. When something goes wrong, the Investigator gathers live facts, the Knowledge Agent finds relevant internal runbooks, and the Boss combines both into a diagnosis and pauses for an engineer's decision. The AI can recommend actions, but the workflow records a human approval instead of executing a repair itself.
