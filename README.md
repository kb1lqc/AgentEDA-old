# AgentEDA

[![ci](https://github.com/kb1lqc/AgentEDA/actions/workflows/ci.yml/badge.svg)](https://github.com/kb1lqc/AgentEDA/actions/workflows/ci.yml)

Circuit design with worst-case analysis, run from Claude Code. The agent does the work; you make the decisions and
check what a machine can't.

- [AgentEDA-Parts](https://github.com/kb1lqc/AgentEDA-Parts): parts library, every number cited to its datasheet page
- [AgentEDA-Blocks](https://github.com/kb1lqc/AgentEDA-Blocks): reusable circuit blocks with analysis and schematics

## Quick start

In Claude Code, in an empty folder:

```
/plugin marketplace add kb1lqc/AgentEDA
/plugin install agenteda@agenteda
```

Restart Claude Code and say **"set me up"**.

To update: `/plugin marketplace update agenteda`. Using claude.ai/code instead:
[cloud setup](docs/reference.md#cloud-environment-in-detail).

## Usage

| Say | You get |
|---|---|
| "Where do things stand?" | Each block's label and what is left |
| Drop a datasheet PDF: "add this part" | The part, imported and cited |
| "New block: \<your brief\>" | A spec to approve, then the circuit, analysis and schematic ([writing a brief](docs/examples.md#4-create-a-reusable-block-the-ina229-path)) |
| "Show me the INA229 bench" | The schematic in your browser |
| "Review the INA229 formulas" | One card at a time; reply `ok` |
| "Get it ready to push" | CI's checks, then a pull request |
| `/agenteda:release parts v0.14.0` | A release, after you approve the plan |

The agent asks before any decision that is yours, and never merges or releases on its own. It runs the review flow in Claude Code, and a stamp exists only because you approve the exact stamp command at the permission prompt.

## Documentation

- [Examples](docs/examples.md): first session, adding a part, checking numbers, building a block and a board, releasing
- [Reference](docs/reference.md): what runs underneath, troubleshooting, developing the plugin
