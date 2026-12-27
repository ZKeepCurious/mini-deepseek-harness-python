import { useCallback, useState } from "react";
import {
  agentTeamProjectionOf,
  setAgentTeamEnabled,
  type TeamProjection,
  type TeamTaskView,
} from "../wire/agentTeams";
import { RpcFailure } from "../wire";

interface Props {
  sessionId: string;
  isRootSession: boolean;
  projection: unknown;
  onProjectionChange?: () => void;
}

function sortTasks(tasks: TeamTaskView[]): TeamTaskView[] {
  const rank = (task: TeamTaskView): number => {
    if (task.status === "in_progress") return 0;
    if (task.status === "pending") return 1;
    return 2;
  };
  return [...tasks].sort((left, right) => {
    const delta = rank(left) - rank(right);
    if (delta !== 0) return delta;
    if (left.status === "completed" && right.status === "completed") {
      return right.revision - left.revision;
    }
    return left.id.localeCompare(right.id);
  });
}

export function TeamPanel({ sessionId, isRootSession, projection, onProjectionChange }: Props) {
  const team = agentTeamProjectionOf(projection);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = useCallback(async () => {
    if (team === null || pending) return;
    setPending(true);
    setError(null);
    try {
      await setAgentTeamEnabled(sessionId, !team.enabled);
      onProjectionChange?.();
    } catch (err) {
      const message =
        err instanceof RpcFailure ? err.message : err instanceof Error ? err.message : String(err);
      setError(message);
    } finally {
      setPending(false);
    }
  }, [onProjectionChange, pending, sessionId, team]);

  if (!isRootSession) return null;

  const enabled = team?.enabled === true;
  const visible = sortTasks(team?.tasks ?? []).filter((task) => task.status !== "deleted");
  const showTasks = enabled && visible.length > 0;

  return (
    <div className="panel team-panel" data-session={sessionId}>
      <div className="panel-header" style={{ fontSize: 12 }}>
        智能体团队协作
        <span className="spacer" />
        <span className="dim">{enabled ? "开" : "关"}</span>
      </div>
      <div className="panel-body team-panel-body">
        <label className="team-toggle-row">
          <input
            type="checkbox"
            checked={enabled}
            disabled={pending || team === null}
            onChange={() => void toggle()}
          />
          <span>开启智能体团队协作</span>
        </label>
        {error !== null && (
          <p className="dim" role="alert">
            {error}
          </p>
        )}
        {team?.failure !== undefined && (
          <div className="dim" role="status">
            {team.failure}
          </div>
        )}
        {showTasks && (
          <>
            <div className="panel-header" style={{ fontSize: 12, marginTop: 8 }}>
              共享任务
            </div>
            <ul className="team-task-list">
              {visible.map((task) => {
                const blocked = task.status === "pending" && !task.ready;
                return (
                  <li className="team-task-row" key={task.id}>
                    <span className="team-task-subject">{task.subject}</span>
                    <span className="badge idle">
                      {blocked ? "阻塞" : task.status === "in_progress" ? "进行中" : task.status === "pending" ? "待处理" : "已完成"}
                    </span>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}