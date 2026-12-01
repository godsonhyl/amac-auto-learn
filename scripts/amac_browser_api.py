"""在页面上下文调用平台自带 MtsWebApiControll，接口签名由页面 JS 自己算，零偏差。

下面的 API_KEY / TENANT 是平台前端 JS 里下发的公开常量（任何访客打开页面
都能拿到），不是个人凭据、也不含账号信息。平台换版后若签名校验失败，
从页面 JS 里重新取即可，或用环境变量 AMAC_API_KEY / AMAC_TENANT 覆盖。
"""
import os

API_ROOT = os.environ.get("AMAC_API_ROOT", "https://api-amac.ataschool.cn/")
API_KEY = os.environ.get("AMAC_API_KEY", "HCA4e2ck!NN^PcgM")
TENANT = os.environ.get("AMAC_TENANT", "4DE41A12-85A9-D8C0-22ED-39D75ABE6042")


def _ctrl_js():
    return """(args) => {
        const ac = new window.MtsWebApiControll(args.api, args.key, false);
        return ac;
    }"""


def call(page, method, params, timeout=30):
    """在页面里同步调用一个 API 方法（Promise 转同步）"""
    js = """async ({method, params, api, key}) => {
        const ac = new window.MtsWebApiControll(api, key, false);
        const fn = {
            getCourse: 'getCourse', getForm: 'getStruct', syncTime: 'syncTime',
            getVedioUrl: 'getVedioForKTTXUrl', getSingelCourse: 'getSingelCourse'
        }[method];
        return await new Promise((resolve) => {
            ac[fn](params, (r) => resolve(r), (e) => resolve({error: String(e)}));
        });
    }"""
    return page.evaluate(js, {"method": method, "params": params,
                              "api": API_ROOT, "key": API_KEY})


def course_structure(page, guid, sid):
    r = call(page, "getCourse", {
        "studentId": sid, "courseGuid": guid, "studentCourseId": 0,
        "fromClassGuid": "", "tenantGuid": TENANT, "et": 0})
    out = []
    try:
        for top in r["data"]["courseStructure"]:
            for ch in top.get("children", []):
                out.append({
                    "id": ch.get("chapterId"), "name": ch.get("name"),
                    "type": ch.get("chapterType"),
                    "isFinish": ch.get("isFinish"),
                    "studySecond": ch.get("studySecond"),
                    "duration": ch.get("duration"),
                    "isLock": ch.get("isLock"),
                })
    except Exception:
        pass
    return out, r


def quiz_form(page, guid, sid, chapter_id, scid=0, is_explain=""):
    """获取章测验题目结构"""
    r = call(page, "getForm", {
        "studentId": sid, "courseGuid": guid, "chapterId": chapter_id,
        "fromClassGuid": "", "studentCourseId": scid, "isExplain": is_explain})
    return r
