import { describe, expect, it } from "vitest";

import { normalizeErrorPayload } from "./http";

describe("normalizeErrorPayload", () => {
  it("原样透传后端业务错误", () => {
    const payload = { code: "invalid_credentials", message: "邮箱或密码不正确", details: [] };
    expect(normalizeErrorPayload(payload, 401)).toEqual(payload);
  });

  it("把 FastAPI 的 detail 结构收敛为 forbidden_origin", () => {
    expect(normalizeErrorPayload({ detail: "来源不被允许" }, 403)).toEqual({
      code: "forbidden_origin",
      message: "请求来源校验失败，请刷新页面后重试",
      details: [],
    });
  });

  it("429 无 JSON 体时也能给出限流错误码", () => {
    expect(normalizeErrorPayload(null, 429).code).toBe("too_many_attempts");
  });

  it("结构不完整时退化为 unknown_error", () => {
    expect(normalizeErrorPayload({ code: "x" }, 500).code).toBe("unknown_error");
  });
});
