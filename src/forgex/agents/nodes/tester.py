"""Tester workflow node using FORGEX's supervised test runner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from forgex.agents.nodes.base import AgentNode
from forgex.agents.roles.tester import TesterRole
from forgex.core.orchestrator import ForgexState
from forgex.runtime.supervisor import ProcessSupervisor
from forgex.tools.testing.toolkit import TestingToolkit


class TesterNode(AgentNode):
    """Runs real tests independently of model-generated verification claims."""

    node_name = "tester"
    state_key = "test_report"

    def __init__(self, role: TesterRole | None = None, model: Any = None) -> None:
        super().__init__(role or TesterRole(model=model))

    async def __call__(self, state: ForgexState) -> dict[str, Any]:
        # Verification must not depend on the LLM returning valid JSON.
        workspace = Path(state.get("workspace") or Path.cwd()).expanduser().resolve()
        report: dict[str, Any] = {
            "verified": False,
            "next_action": "investigate",
            "summary": "Tests have not been executed.",
            "failures": [],
            "test_output": "",
        }

        if not workspace.is_dir():
            report.update(
                next_action="fix",
                summary="Test verification could not start: workspace is missing.",
                failures=[f"Workspace does not exist: {workspace}"],
            )
        else:
            supervisor = ProcessSupervisor()
            try:
                toolkit = TestingToolkit(workspace, supervisor)
                detected = toolkit.detect_framework()
                request = toolkit.build_request(
                    framework=detected.framework,
                    timeout_seconds=90.0,
                )
                result = await toolkit.run_tests(request)
                output = "\n".join(
                    part for part in (result.stdout, result.stderr) if part
                )
                verified = bool(result.success)
                report.update(
                    verified=verified,
                    next_action="complete" if verified else "fix",
                    summary=(
                        f"Tests passed ({result.passed} passed, {result.failed} failed)."
                        if verified
                        else f"Tests did not pass (status: {result.status.value})."
                    ),
                    failures=(
                        []
                        if verified
                        else [
                            output.strip()
                            or f"Test runner finished with status: {result.status.value}"
                        ]
                    ),
                    test_output=output,
                    test_framework=result.framework.value,
                    test_status=result.status.value,
                    test_exit_code=result.exit_code,
                    test_duration_seconds=result.duration_seconds,
                    passed=result.passed,
                    failed=result.failed,
                )
            except Exception as exc:
                report.update(
                    next_action="investigate",
                    summary="Test verification failed; implementation is unverified.",
                    failures=[f"Test runner error: {exc!s}"],
                )
            finally:
                await supervisor.shutdown()

        update: dict[str, Any] = {
            "current_agent": self.node_name,
            self.state_key: report,
            "output": report,
            "error": "; ".join(report["failures"]),
        }
        metadata = dict(state.get("metadata") or {})
        metadata["test_cycles"] = int(metadata.get("test_cycles", 0)) + 1
        update["metadata"] = metadata
        return update


__all__ = ["TesterNode"]
