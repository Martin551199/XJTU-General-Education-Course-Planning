// Evaluated only in the official JWXT tab. Return a small projection, never the raw response.
// eslint-disable-next-line @typescript-eslint/no-unused-expressions -- Playwright evaluates this file as a single function expression.
async ({action, term}) => {
  if (location.origin !== "https://jwxt.xjtu.edu.cn" || !location.pathname.startsWith("/jwapp/"))
    throw Error("origin");
  async function read(path, form) {
    const response = await fetch("/jwapp/sys/" + path, {
      method: form ? "POST" : "GET",
      body: form ? new URLSearchParams(form) : undefined,
      mode: "same-origin", redirect: "error", cache: "no-store",
      headers: {"X-Requested-With": "XMLHttpRequest"},
      signal: AbortSignal.timeout(20000)
    });
    if (!response.ok) throw Error("request");
    const packet = await response.json();
    if (packet.code != null && String(packet.code) !== "0") throw Error("response");
    return packet.datas;
  }
  if (action === "role") {
    const data = await read("homeapp/api/home/currentUser.do");
    return data.userGroups.some(g => [true, 1, "1", "true"].includes(g.currentRole)
      && g.roleName?.includes("学生"));
  }
  const grades = action === "grades";
  if (!grades && (action !== "schedule" || !/^\d{4}-\d{4}-[123]$/.test(term))) throw Error("request");
  const key = grades ? "xscjcx" : "xskcb";
  const path = grades ? "cjcx/modules/cjcx/xscjcx.do" : "wdkb/modules/xskcb/xskcb.do";
  const filter = grades ? {querySetting: JSON.stringify([{
    name: "SFYX", caption: "是否有效", linkOpt: "AND", builder: "m_value_equal",
    builderList: "cbl_m_List", value: "1", value_display: "是"
  }])} : {XNXQDM: term};
  const fields = ["KCM","KCH","KXH","JXBMC","XF","XNXQDM","KCXZDM_DISPLAY","KCXZ",
    "KCLBDM_DISPLAY","XGXKLBDM_DISPLAY","XGXKLBDM",
    ...(grades ? ["SFJG","SFYX"] : [
      "SKJS","JASMC","SKXQ","KSJC","JSJC","SKZC",
      "SYXMMC","SFSY","SFXY","KCLX","KCLXDM_DISPLAY","SKFSDM_DISPLAY","SKFS"
    ])];
  const result = [], pages = new Set();
  let expected;
  for (let pageNumber = 1; pageNumber <= 50; pageNumber++) {
    const data = (await read(path, {...filter, pageNumber, pageSize: 1000}))[key];
    if (!Array.isArray(data.rows)) throw Error("rows");
    if (grades && data.rows.some(row => !Object.hasOwn(row, "SFJG"))) throw Error("grade format");
    const rows = data.rows.map(row => Object.fromEntries(fields.map(name =>
      [name, String(row[name] ?? "").trim()])));
    const fingerprint = JSON.stringify(rows);
    if (pages.has(fingerprint)) throw Error("repeat");
    pages.add(fingerprint);
    result.push(...rows);
    if (data.totalSize != null && data.totalSize !== "") {
      const total = Number(data.totalSize);
      if (!Number.isSafeInteger(total) || total < result.length ||
          (expected !== undefined && expected !== total)) throw Error("total");
      expected = total;
    }
    if (expected === result.length || (expected === undefined && rows.length < (Number(data.pageSize) || 1000)))
      return result;
    if (!rows.length) throw Error("incomplete");
  }
  throw Error("pages");
}
