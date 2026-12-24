# CEZEL Core Architecture

## Purpose
CEZEL Core is the foundation for an independently operated AI ecosystem and its first-party API boundary.

## Core roles
- **AI-1:** analysis, logic, mathematics, and planning.
- **AI-2:** software development, coding, and engineering.
- **AI-3:** research, creativity, and strategy.

These names describe planned responsibilities. They do not imply that trained models or inference services are currently available.

## Evolution workflow
1. A core proposes a change.
2. The change is applied in an isolated development branch or test environment.
3. Automated tests and security checks run.
4. A human reviews and approves the change.
5. A versioned release is deployed with a rollback path.

No AI core may silently modify production code, credentials, access controls, or another core's memory.

## API principles
- Keep internal endpoints authenticated.
- Use separate credentials and least-privilege access for services.
- Never commit secrets, tokens, private keys, or personal data.
- Do not return fabricated model output when no inference backend is configured.
- Log security-relevant actions without storing unnecessary sensitive content.

## Current implementation status
This document records the intended architecture. It is not evidence that model training, inference, persistent memory, or production deployment has been completed.
