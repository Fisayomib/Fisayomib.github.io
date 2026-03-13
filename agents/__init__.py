"""
Agent package — specialised autonomous modules that consume events and take actions.

Phase 1 agents:
  - MarketMonitorAgent: Subscribes to data events, logs feed state, enforces circuit breakers

Future agents (Phase 2+):
  - AnalysisAgent:   Runs market structure and SMC analysis on new candles
  - DecisionAgent:   Scores setups and invokes LLM reasoning
  - ExecutionAgent:  Manages trade lifecycle
"""
