// `remoteAccess/follow` grants snapshot stream (alignment: packages/api/remote-access).
// Owner baseline: {type:'baseline', owner:true}. Non-owner: grants upsert/remove.

export type RemoteAccessGrant = {
  resource: { kind: string; id?: string };
  actions: string[];
};

export type RemoteAccessFrame =
  | { type: "baseline"; owner: true }
  | { type: "baseline"; owner: false; grants: RemoteAccessGrant[] }
  | { type: "upsert"; grant: RemoteAccessGrant }
  | { type: "remove"; resource: { kind: string; id?: string } };

export function parseRemoteAccessFrame(value: unknown): RemoteAccessFrame | null {
  if (typeof value !== "object" || value === null) return null;
  const record = value as Record<string, unknown>;
  if (record.type === "baseline" && record.owner === true) {
    return { type: "baseline", owner: true };
  }
  if (record.type === "baseline" && record.owner === false && Array.isArray(record.grants)) {
    return {
      type: "baseline",
      owner: false,
      grants: record.grants as RemoteAccessGrant[],
    };
  }
  if (record.type === "upsert" && typeof record.grant === "object" && record.grant !== null) {
    return { type: "upsert", grant: record.grant as RemoteAccessGrant };
  }
  if (record.type === "remove" && typeof record.resource === "object" && record.resource !== null) {
    return {
      type: "remove",
      resource: record.resource as { kind: string; id?: string },
    };
  }
  return null;
}

export function allowsAction(
  frames: RemoteAccessFrame[],
  resource: { kind: string; id?: string },
  action: string
): boolean {
  let grants: RemoteAccessGrant[] = [];
  for (const frame of frames) {
    if (frame.type === "baseline" && frame.owner) return true;
    if (frame.type === "baseline" && !frame.owner) grants = frame.grants ?? [];
    if (frame.type === "upsert") {
      grants = grants.filter((g) => JSON.stringify(g.resource) !== JSON.stringify(frame.grant.resource));
      grants.push(frame.grant);
    }
    if (frame.type === "remove") {
      grants = grants.filter((g) => JSON.stringify(g.resource) !== JSON.stringify(frame.resource));
    }
  }
  return grants.some(
    (g) => JSON.stringify(g.resource) === JSON.stringify(resource) && g.actions.includes(action)
  );
}