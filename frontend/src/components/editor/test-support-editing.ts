import type { FakeDoc, FakeServer } from "@/components/explorer/test-support";
import { detail } from "@/components/explorer/test-support-upload";

// 시험용 가짜 서버의 편집 부분(API 명세서 3절 "앱 안 문서 편집", 이슈 10). 서버 규칙 중 화면에 보이는 것만 흉내 낸다:
// 문서당 임대 하나(토큰, 남이 쥐면 읽기 전용), 내 임시 저장(draft_id, 기준 버전), 자동 저장의 임대 연장과 EDIT_LEASE_LOST·VERSION_CONFLICT,
// 저장(첫 저장 scope), 충돌 사본(사용자·문서당 하나, 덮기는 replace_existing), 크기 상한과 스키마 위반.

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const problem = (status: number, code: string, extra: Record<string, unknown> = {}) =>
  new Response(JSON.stringify({ status, code, title: code, detail: "", request_id: "req-1", recovery: "", ...extra }), {
    status,
    headers: { "Content-Type": "application/problem+json" },
  });

export const EDITOR_LIMIT_BYTES = 2 * 1024 * 1024;
export const ME = "7";
export const OTHER = "9";
const NAMES: Record<string, string> = { [ME]: "김서연", [OTHER]: "김하늘" };

type Draft = { id: string; base_version_id: string | null; kind: "DRAFT" | "CONFLICT_COPY"; schema_version: number; content: string; updated_at: string };
type Version = { id: string; version_no: number; content: string };
type Lease = { userId: string; token: string };
export type EditDoc = { versions: Version[]; lease: Lease | null; drafts: Map<string, Draft>; copies: Map<string, Draft> };

let counter = 0;
const uid = (prefix: string) => `${prefix}-${(counter += 1).toString(16).padStart(8, "0")}-0000-4000-8000-000000000000`;

export class EditingState {
  docs = new Map<string, EditDoc>();
  /** 편집 시작이 이 문서의 최신 버전을 편집기가 담을 수 없다고 거절한다. */
  openRefusal = new Map<string, "TOO_LARGE" | "NUL">();
  clock = "2026-12-13T03:04:00Z";

  seed(docId: string, versions: string[] = []): EditDoc {
    const doc: EditDoc = { versions: versions.map((content, index) => ({ id: uid("ver"), version_no: index + 1, content })), lease: null, drafts: new Map(), copies: new Map() };
    this.docs.set(docId, doc);
    return doc;
  }

  doc(docId: string): EditDoc {
    return this.docs.get(docId) ?? this.seed(docId);
  }

  latest(docId: string): Version | null {
    return this.doc(docId).versions.at(-1) ?? null;
  }

  draft(docId: string, userId = ME): Draft | undefined {
    return this.doc(docId).drafts.get(userId);
  }

  /** 다른 사용자가 임대를 잡는다(내 토큰은 죽는다). */
  otherTakesLease(server: FakeServer, docId: string, userId = OTHER) {
    this.doc(docId).lease = { userId, token: uid("tok") };
    this.syncEditingBy(server, docId);
  }

  releaseLease(server: FakeServer, docId: string) {
    this.doc(docId).lease = null;
    this.syncEditingBy(server, docId);
  }

  /** 다른 사용자가 새 버전을 저장한다(내 임시 저장의 기준 버전이 낡는다). */
  otherSavesVersion(server: FakeServer, docId: string, content: string): Version {
    const doc = this.doc(docId);
    const version: Version = { id: uid("ver"), version_no: (doc.versions.at(-1)?.version_no ?? 0) + 1, content };
    doc.versions.push(version);
    const fake = server.documents.find((item) => item.id === docId);
    if (fake) {
      fake.lifecycle = "READY";
      fake.active_version = { version_no: version.version_no };
    }
    return version;
  }

  private syncEditingBy(server: FakeServer, docId: string) {
    const fake = server.documents.find((item) => item.id === docId);
    const lease = this.doc(docId).lease;
    if (fake) fake.editing_by = lease ? { display_name: NAMES[lease.userId] } : null;
  }

  private body(doc: EditDoc, lease: Lease | null, holder: string | null, draft: Draft | null, source: string | null) {
    const latest = doc.versions.at(-1);
    return {
      read_only: lease === null,
      lease: lease ? { token: lease.token, expires_at: "2026-12-13T03:14:00Z" } : null,
      locked_by: lease === null && holder ? { display_name: NAMES[holder] } : null,
      draft,
      latest_version: latest ? { id: latest.id, version_no: latest.version_no } : null,
      source_content: source,
    };
  }

  private invalid(content: unknown): Response | null {
    if (typeof content !== "string" || content.includes("\u0000")) return problem(422, "EDITOR_SCHEMA_VIOLATION", { next_action: "CONTACT_OPERATOR" });
    if (new TextEncoder().encode(content).length > EDITOR_LIMIT_BYTES) return problem(413, "LIMIT_EXCEEDED", { limit_kind: "EDITOR_BYTES", recovery: "내용을 줄여 다시 저장하세요." });
    return null;
  }

  handle(server: FakeServer, method: string, path: string, body: any): Response | "network" | null {
    const docId = /\/documents\/([^/]+)\/(edit-lease|draft|save|conflict-copy)\//.exec(path)?.[1];
    if (!docId) return null;
    if (server.role !== "ADMIN") return problem(403, "ROLE_REQUIRED");
    const fake = server.documents.find((item) => item.id === docId);
    if (!fake) return problem(404, "NOT_FOUND");
    const doc = this.doc(docId);
    const latest = doc.versions.at(-1) ?? null;
    const holderIsOther = doc.lease && doc.lease.userId !== ME;

    if (path.endsWith("/edit-lease/") && method === "POST") {
      if (fake.format !== "md" && fake.format !== "txt") return problem(409, "DOCUMENT_STATE_CONFLICT");
      const refusal = this.openRefusal.get(docId);
      if (refusal === "NUL") return problem(422, "EDITOR_SCHEMA_VIOLATION", { next_action: "CONTACT_OPERATOR" });
      if (refusal === "TOO_LARGE") return problem(413, "LIMIT_EXCEEDED", { limit_kind: "EDITOR_BYTES" });
      if (holderIsOther) return json(this.body(doc, null, doc.lease!.userId, doc.drafts.get(ME) ?? null, latest?.content ?? ""));
      doc.lease = { userId: ME, token: uid("tok") };
      this.syncEditingBy(server, docId);
      let draft = doc.drafts.get(ME);
      if (!draft) {
        draft = { id: uid("drf"), base_version_id: latest?.id ?? null, kind: "DRAFT", schema_version: 1, content: latest?.content ?? "", updated_at: this.clock };
        doc.drafts.set(ME, draft);
      }
      return json(this.body(doc, doc.lease, null, draft, latest?.content ?? ""));
    }

    if (path.endsWith("/draft/conflict-copy/") && method === "POST") {
      const draft = doc.drafts.get(ME);
      if (!latest) return problem(409, "DOCUMENT_STATE_CONFLICT");
      if (!draft || draft.id !== body.draft_id) return problem(409, "VERSION_CONFLICT");
      const existing = doc.copies.get(ME);
      if (existing && !body.replace_existing) return problem(409, "DOCUMENT_STATE_CONFLICT", { existing_conflict_copy: { id: existing.id, updated_at: existing.updated_at } });
      if (holderIsOther) {
        doc.copies.set(ME, { ...draft, kind: "CONFLICT_COPY", updated_at: this.clock });
        doc.drafts.delete(ME);
        return json({ conflict_copy: { id: draft.id, updated_at: this.clock }, ...this.body(doc, null, doc.lease!.userId, null, latest.content) });
      }
      doc.lease = { userId: ME, token: uid("tok") };
      this.syncEditingBy(server, docId);
      doc.copies.set(ME, { ...draft, kind: "CONFLICT_COPY", updated_at: this.clock });
      const fresh: Draft = { id: uid("drf"), base_version_id: latest.id, kind: "DRAFT", schema_version: 1, content: latest.content, updated_at: this.clock };
      doc.drafts.set(ME, fresh);
      return json({ conflict_copy: { id: draft.id, updated_at: this.clock }, ...this.body(doc, doc.lease, null, fresh, latest.content) });
    }

    if (path.endsWith("/conflict-copy/") && method === "GET") {
      const copy = doc.copies.get(ME);
      return copy ? json(copy) : problem(404, "NOT_FOUND");
    }

    if (path.endsWith("/draft/") && method === "GET") {
      const draft = doc.drafts.get(ME);
      return draft ? json(draft) : problem(404, "NOT_FOUND");
    }

    if (path.endsWith("/draft/") && method === "PUT") {
      const invalid = this.invalid(body.content);
      if (invalid) return invalid;
      const draft = doc.drafts.get(ME);
      const mine = doc.lease?.userId === ME && doc.lease.token === body.lease_token;
      if (!mine && doc.lease?.userId === ME) return problem(409, "EDIT_LEASE_LOST");
      if (!draft || draft.id !== body.draft_id || draft.base_version_id !== body.base_version_id) return problem(409, "VERSION_CONFLICT");
      draft.content = body.content;
      draft.updated_at = this.clock;
      if (!mine) return problem(409, "EDIT_LEASE_LOST");
      return json({ updated_at: this.clock, lease: { expires_at: "2026-12-13T03:14:00Z" } });
    }

    if (path.endsWith("/save/") && method === "POST") {
      const draft = doc.drafts.get(ME);
      const firstSave = fake.lifecycle === "DRAFT";
      if (firstSave && !body.scope) return problem(400, "INVALID_INPUT");
      if (doc.lease && doc.lease.userId !== ME) return problem(409, "EDIT_LEASE_LOST");
      if (doc.lease && doc.lease.token !== body.lease_token) return problem(409, "EDIT_LEASE_LOST");
      if (!draft || draft.id !== body.draft_id || draft.base_version_id !== (latest?.id ?? null)) return problem(409, "VERSION_CONFLICT");
      if (draft.content === "") return problem(400, "INVALID_INPUT");
      const invalid = this.invalid(draft.content);
      if (invalid) return invalid;
      if (firstSave) {
        fake.visibility = body.scope.visibility === "ORG" ? { type: "ORG", departments: [] } : { type: "DEPARTMENTS", departments: body.scope.department_ids.map((id: string) => ({ id, name: "구매팀" })) };
      }
      const version: Version = { id: uid("ver"), version_no: (latest?.version_no ?? 0) + 1, content: draft.content };
      doc.versions.push(version);
      draft.id = uid("drf");
      draft.base_version_id = version.id;
      fake.lifecycle = "READY";
      fake.target_job = { id: uid("job"), status: "QUEUED", version_no: version.version_no, failure: null };
      return json({ ...detail(server, fake as FakeDoc), job: fake.target_job, version: { id: version.id, version_no: version.version_no }, draft: { id: draft.id, base_version_id: version.id } }, 202);
    }
    return null;
  }
}
