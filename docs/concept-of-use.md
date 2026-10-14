# Knowledge OS concept of use

## Functionality
Knowledge OS is a library of its users' information resources. Knowledge OS receives a resource as input, stores it, and on request provides it in readable form to an interested agent: a person, an AI agent, or another application.

## Implementation
In use, Knowledge OS runs as an application deployed on a remote server.
The system's interfaces with the outside world:

- Frontend. Used to work with the contents of Knowledge OS and to configure the system.
- Telegram chat. Entry point for resources that need to be saved.
- LLM providers. Used for advanced processing of incoming resources.
- Deposits. External systems reachable over the internet. The body of a resource is downloaded from them on request.
- API for external consumers.
- MCP for AI agents.

