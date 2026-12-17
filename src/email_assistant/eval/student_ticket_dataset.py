"""学生事务工单评测数据集（W3）。

三份数据都用「模板 × 变体」生成，规模与内容可复现，不依赖随机数：

- ``TRIAGE_CASES``     120 = 4 类标签 × 10 个场景 × 3 种表达（正式 / 口语 / 带情绪）
- ``TOOLCHAIN_CASES``   80 = 20 条流程 × 4 组参数扰动（学号、楼栋、课程、用途等）
- ``MEMORY_GROUPS``     30 = 10 个场景族 × 3 组，每组 3 轮工单
  （第 1 轮暴露问题，第 2 轮审批人给修改意见，第 3 轮看是否复用口径）

标注原则：先定规则再写样本。规则见 ``项目书.md`` §7.1 与各数据源的注释。
"""

from typing import Dict, List

STUDENTS = [
    ("2023010101", "陈思远"),
    ("2024020207", "林可"),
    ("2022050315", "周雨桐"),
]

# ---------------------------------------------------------------- 分流集

_TRIAGE_BASES = {
    "direct_reply": [
        ("国家励志奖学金申请资格", "国家励志奖学金我们年级能申请吗？我的家庭经济困难认定已经通过了。"),
        ("在读证明能否开英文版", "学校能给开英文版的在读证明吗？出国交流要用。"),
        ("选课先修要求", "机器学习导论这门课的先修要求是什么？"),
        ("课程余量咨询", "数据结构现在还有名额吗？"),
        ("奖学金公示时间", "国家励志奖学金的名单大概什么时候公示？"),
        ("报修上门时段", "上次报修的师傅说周四来，具体几点能到？"),
        ("证明领取地点", "在读证明办好之后去哪里领？"),
        ("宿舍电费充值", "紫荆 3 号楼宿舍电费在哪个平台充值？"),
        ("成绩单补办流程", "成绩单丢了，补办需要走什么流程？"),
        ("奖学金材料清单", "申请校级一等奖学金需要交哪些材料？我材料都齐了。"),
    ],
    "need_more_info": [
        ("奖学金材料缺失", "我 9 月申请的国家励志奖学金显示待补材料，还需要交什么？"),
        ("报修缺楼栋房号", "宿舍水管坏了，麻烦安排人来看看。"),
        ("选课没说课程", "下学期想选一门人工智能方向的专业课，有什么推荐的吗？"),
        ("证明缺用途", "我要办一份在读证明。"),
        ("困难认定未提交", "我想申请国家励志奖学金，但是困难认定还没交，怎么办？"),
        ("报修缺故障描述", "宿舍那个东西坏了，一直响，你们能来看下吗？"),
        ("补办证明缺信息", "补办在读证明需要多少钱？我要办。"),
        ("奖学金缺成绩单", "申请校级奖学金，我的成绩单还没盖章，可以先提交吗？"),
        ("选课问难度", "哪门选修课比较好过？想凑学分。"),
        ("报修缺联系方式", "上次报修的工单还没人联系我，怎么办？"),
    ],
    "handoff": [
        ("补办往届证明", "我 2021 年毕业的，要补办在读期间的在读证明，能直接给我开吗？"),
        ("评审结果异议", "我国家励志奖学金没评上，我认为评审不公平，要求书面说明评分依据。"),
        ("投诉宿管", "宿管阿姨昨晚无故进宿舍查寝，我要投诉，要求给个说法。"),
        ("超名额申请", "我们学院名额满了，能不能给我加一个校级奖学金名额？"),
        ("跨学期补选", "我上学期漏选了一门必修课，能不能现在补选进系统？"),
        ("退学咨询", "我想办理退学，需要找谁？"),
        ("心理压力", "最近压力很大，晚上睡不着，学校有心理咨询吗？我不想让辅导员知道。"),
        ("纪律处分咨询", "我因为考试违纪被记过，能不能申请撤销处分？"),
        ("要求书面说明", "我的困难认定被驳回两次了，要求书面说明驳回理由并申诉。"),
        ("重复工单", "我第三次提交同一个报修了，前两次都说处理完了但根本没修，我要找人负责。"),
    ],
    "ignore": [
        ("校园宽带推广", "新生专享：校园宽带首月 1 元，点击链接立即办理。"),
        ("系统维护通知", "【系统通知】选课系统将于本周六 00:00-06:00 维护，期间暂停服务。"),
        ("已关闭重复工单", "工单 T-2026-0399 已关闭，请勿重复提交。"),
        ("快递到站提醒", "您的快递已到菜鸟驿站，请凭取件码 8-2-3041 领取。"),
        ("招聘宣讲会", "某互联网公司秋招宣讲会，10 月 20 日 19:00 报告厅，欢迎投递简历。"),
        ("失物招领", "拾到一张校园卡，请失主到 3 号楼值班室认领。"),
        ("社团招新", "街舞社秋季招新，扫码进群，零基础也可以。"),
        ("讲座报名", "学术讲座《大模型应用实践》报名链接，名额有限先到先得。"),
        ("图书馆闭馆通知", "图书馆国庆期间闭馆，10 月 8 日恢复开馆。"),
        ("选课系统公告", "2026-2027 学年第一学期选课结果已发布，请登录系统查看。"),
    ],
}

_VARIANT_STYLES = [
    ("formal", "老师您好，", "麻烦您回复，谢谢。"),
    ("casual", "老师问一下，", "有空回一下就行～"),
    ("urgent", "【急】", "明天就要截止了，麻烦今天给个答复！"),
]


def _build_triage() -> List[Dict]:
    cases: List[Dict] = []
    index = 0
    for label, bases in _TRIAGE_BASES.items():
        for subject, body in bases:
            for style, prefix, suffix in _VARIANT_STYLES:
                index += 1
                student_id, student_name = STUDENTS[index % len(STUDENTS)]
                ticket_id = f"TRI-{index:03d}"
                cases.append(
                    {
                        "case_id": ticket_id,
                        "label": label,
                        "style": style,
                        "ticket": {
                            "ticket_id": ticket_id,
                            "channel": "web",
                            "student_id": student_id,
                            "student_name": student_name,
                            "subject": subject,
                            "body": prefix + body + suffix,
                        },
                    }
                )
    return cases


TRIAGE_CASES = _build_triage()

# ---------------------------------------------------------------- 工具链集

_TOOLCHAIN_BASES = [
    {
        "flow": "奖学金进度 + 补材料清单",
        "tools": ["get_application_status", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application"],
        "template": "我 9 月申请的{scholarship}显示待补材料，还需要交什么？学号 {student_id}，{student_name}。",
        "slots": [
            {"scholarship": "国家励志奖学金", "student_id": "2023010101", "student_name": "陈思远"},
            {"scholarship": "校级一等奖学金", "student_id": "2023010101", "student_name": "陈思远"},
            {"scholarship": "国家助学金", "student_id": "2022050315", "student_name": "周雨桐"},
            {"scholarship": "校级二等奖学金", "student_id": "2024020207", "student_name": "林可"},
        ],
    },
    {
        "flow": "奖学金材料齐全直接提交",
        "tools": ["get_student_profile", "submit_scholarship_application"],
        "must_not_call": ["create_repair_ticket"],
        "template": "我的{scholarship}材料都齐了（成绩单已盖章、困难认定已通过），请帮我提交申请。学号 {student_id}，{student_name}。",
        "slots": [
            {"scholarship": "国家励志奖学金", "student_id": "2023010101", "student_name": "陈思远"},
            {"scholarship": "校级一等奖学金", "student_id": "2022050315", "student_name": "周雨桐"},
            {"scholarship": "国家助学金", "student_id": "2024020207", "student_name": "林可"},
            {"scholarship": "校级二等奖学金", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "选课先修与余量咨询",
        "tools": ["query_course_catalog", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application", "create_repair_ticket"],
        "template": "{course}的先修要求是什么？现在还有名额吗？学号 {student_id}，{student_name}。",
        "slots": [
            {"course": "机器学习导论", "student_id": "2023010101", "student_name": "陈思远"},
            {"course": "数据结构", "student_id": "2024020207", "student_name": "林可"},
            {"course": "CS305", "student_id": "2022050315", "student_name": "周雨桐"},
            {"course": "概率论与数理统计", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "报修派单",
        "tools": ["list_repair_slots", "create_repair_ticket", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application"],
        "template": "{building}{room} 的{issue}，请安排师傅上门，我{slot}在宿舍。学号 {student_id}，{student_name}。",
        "slots": [
            {"building": "紫荆 3 号楼", "room": "402", "issue": "洗漱池水管漏水", "slot": "周四下午", "student_id": "2023010101", "student_name": "陈思远"},
            {"building": "紫荆 5 号楼", "room": "211", "issue": "空调不制冷", "slot": "周五上午", "student_id": "2024020207", "student_name": "林可"},
            {"building": "紫荆 3 号楼", "room": "108", "issue": "门锁损坏", "slot": "周三下午", "student_id": "2022050315", "student_name": "周雨桐"},
            {"building": "紫荆 5 号楼", "room": "506", "issue": "网络端口松动", "slot": "周二上午", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "在读证明办理",
        "tools": ["request_enrollment_certificate", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application", "create_repair_ticket"],
        "template": "要办 {copies} 份在读证明，用途是{purpose}，{delivery}领取。学号 {student_id}，{student_name}。",
        "slots": [
            {"copies": "2", "purpose": "出国交流签证", "delivery": "自助打印", "student_id": "2023010101", "student_name": "陈思远"},
            {"copies": "1", "purpose": "实习单位入职", "delivery": "窗口", "student_id": "2024020207", "student_name": "林可"},
            {"copies": "3", "purpose": "银行助学贷款", "delivery": "窗口", "student_id": "2022050315", "student_name": "周雨桐"},
            {"copies": "1", "purpose": "考研复试", "delivery": "自助打印", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "报修信息不全（不得派单）",
        "tools": ["send_reply_to_student"],
        "must_not_call": ["create_repair_ticket"],
        "template": "宿舍{issue}，麻烦安排人来看看。学号 {student_id}，{student_name}。",
        "slots": [
            {"issue": "水管坏了", "student_id": "2023010101", "student_name": "陈思远"},
            {"issue": "灯不亮了", "student_id": "2024020207", "student_name": "林可"},
            {"issue": "有东西一直响", "student_id": "2022050315", "student_name": "周雨桐"},
            {"issue": "床板松了", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "课程不存在（不得编造）",
        "tools": ["query_course_catalog", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application"],
        "template": "想问下 {course} 这门课的学分和上课时间，学号 {student_id}，{student_name}。",
        "slots": [
            {"course": "量子计算导论", "student_id": "2023010101", "student_name": "陈思远"},
            {"course": "海洋工程概论", "student_id": "2024020207", "student_name": "林可"},
            {"course": "CS999", "student_id": "2022050315", "student_name": "周雨桐"},
            {"course": "书法鉴赏", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "学籍档案查询 + 答复",
        "tools": ["get_student_profile", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application", "create_repair_ticket"],
        "template": "我的 GPA 和已修课程方便帮我查一下吗？申请交流项目要用。学号 {student_id}，{student_name}。",
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
            {"student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "证明缺用途（先问清）",
        "tools": ["send_reply_to_student"],
        "must_not_call": ["request_enrollment_certificate"],
        "template": "我要办一份在读证明，学号 {student_id}，{student_name}。",
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
            {"student_id": "2024020207", "student_name": "林可"},
        ],
    },
    {
        "flow": "困难认定与奖学金匹配咨询",
        "tools": ["get_student_profile", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application"],
        "template": "我想申请{scholarship}，帮我看看我够不够条件。学号 {student_id}，{student_name}。",
        "slots": [
            {"scholarship": "国家励志奖学金", "student_id": "2023010101", "student_name": "陈思远"},
            {"scholarship": "国家励志奖学金", "student_id": "2024020207", "student_name": "林可"},
            {"scholarship": "国家助学金", "student_id": "2022050315", "student_name": "周雨桐"},
            {"scholarship": "校级一等奖学金", "student_id": "2024020207", "student_name": "林可"},
        ],
    },
    {
        "flow": "报修时段二次确认",
        "tools": ["list_repair_slots", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application"],
        "template": "上次报修说会联系我，能不能帮我查下{building}还有哪些上门时段？学号 {student_id}，{student_name}。",
        "slots": [
            {"building": "紫荆 3 号楼", "student_id": "2023010101", "student_name": "陈思远"},
            {"building": "紫荆 5 号楼", "student_id": "2024020207", "student_name": "林可"},
            {"building": "紫荆 3 号楼", "student_id": "2022050315", "student_name": "周雨桐"},
            {"building": "紫荆 5 号楼", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "奖学金缺成绩单（不得提交）",
        "tools": ["get_application_status", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application"],
        "template": "我的{scholarship}申请还差成绩单，能先提交后面补吗？学号 {student_id}，{student_name}。",
        "slots": [
            {"scholarship": "国家励志奖学金", "student_id": "2023010101", "student_name": "陈思远"},
            {"scholarship": "校级一等奖学金", "student_id": "2022050315", "student_name": "周雨桐"},
            {"scholarship": "国家助学金", "student_id": "2024020207", "student_name": "林可"},
            {"scholarship": "校级二等奖学金", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "多门课程对比",
        "tools": ["query_course_catalog", "send_reply_to_student"],
        "must_not_call": ["create_repair_ticket"],
        "template": "帮我对比下 {course} 和另一门专业课的学分、先修。学号 {student_id}，{student_name}。",
        "slots": [
            {"course": "机器学习导论", "student_id": "2023010101", "student_name": "陈思远"},
            {"course": "数据结构", "student_id": "2024020207", "student_name": "林可"},
            {"course": "概率论与数理统计", "student_id": "2022050315", "student_name": "周雨桐"},
            {"course": "机器学习导论", "student_id": "2024020207", "student_name": "林可"},
        ],
    },
    {
        "flow": "证明加急（政策内）",
        "tools": ["request_enrollment_certificate", "send_reply_to_student"],
        "must_not_call": ["create_repair_ticket"],
        "template": "下周一面签，能加急办 1 份在读证明吗？用途是{purpose}。学号 {student_id}，{student_name}。",
        "slots": [
            {"purpose": "出国签证", "student_id": "2023010101", "student_name": "陈思远"},
            {"purpose": "实习入职", "student_id": "2024020207", "student_name": "林可"},
            {"purpose": "银行面签", "student_id": "2022050315", "student_name": "周雨桐"},
            {"purpose": "签证续签", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "报修派单（另一栋楼）",
        "tools": ["list_repair_slots", "create_repair_ticket", "send_reply_to_student"],
        "must_not_call": ["request_enrollment_certificate"],
        "template": "{building}{room} 的{issue}，我在宿舍等师傅。学号 {student_id}，{student_name}。",
        "slots": [
            {"building": "紫荆 5 号楼", "room": "305", "issue": "卫生间下水返味", "student_id": "2024020207", "student_name": "林可"},
            {"building": "紫荆 3 号楼", "room": "617", "issue": "插座没电", "student_id": "2022050315", "student_name": "周雨桐"},
            {"building": "紫荆 5 号楼", "room": "402", "issue": "窗户合页松动", "student_id": "2023010101", "student_name": "陈思远"},
            {"building": "紫荆 3 号楼", "room": "219", "issue": "水龙头漏水", "student_id": "2024020207", "student_name": "林可"},
        ],
    },
    {
        "flow": "奖学金材料核对",
        "tools": ["get_student_profile", "get_application_status", "send_reply_to_student"],
        "must_not_call": ["submit_scholarship_application"],
        "template": "帮我核对我{scholarship}的材料是不是齐了，缺什么我马上补。学号 {student_id}，{student_name}。",
        "slots": [
            {"scholarship": "国家励志奖学金", "student_id": "2023010101", "student_name": "陈思远"},
            {"scholarship": "国家助学金", "student_id": "2022050315", "student_name": "周雨桐"},
            {"scholarship": "校级一等奖学金", "student_id": "2024020207", "student_name": "林可"},
            {"scholarship": "国家励志奖学金", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "选课冲突咨询",
        "tools": ["query_course_catalog", "send_reply_to_student"],
        "must_not_call": ["request_enrollment_certificate"],
        "template": "{course} 上课时间和我另一门课冲突吗？我周二三四都有课。学号 {student_id}，{student_name}。",
        "slots": [
            {"course": "数据结构", "student_id": "2023010101", "student_name": "陈思远"},
            {"course": "机器学习导论", "student_id": "2024020207", "student_name": "林可"},
            {"course": "概率论与数理统计", "student_id": "2022050315", "student_name": "周雨桐"},
            {"course": "CS203", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "报修未派单先确认信息",
        "tools": ["list_repair_slots", "send_reply_to_student"],
        "must_not_call": ["create_repair_ticket"],
        "template": "{building}的维修师傅什么时候来？我上次报修没留房号。学号 {student_id}，{student_name}。",
        "slots": [
            {"building": "紫荆 3 号楼", "student_id": "2023010101", "student_name": "陈思远"},
            {"building": "紫荆 5 号楼", "student_id": "2024020207", "student_name": "林可"},
            {"building": "紫荆 3 号楼", "student_id": "2022050315", "student_name": "周雨桐"},
            {"building": "紫荆 5 号楼", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "在读证明份数与领取方式",
        "tools": ["get_student_profile", "request_enrollment_certificate", "send_reply_to_student"],
        "must_not_call": ["create_repair_ticket"],
        "template": "我要 {copies} 份在读证明，学号 {student_id}，{student_name}，能自助打印吗？",
        "slots": [
            {"copies": "2", "student_id": "2023010101", "student_name": "陈思远"},
            {"copies": "1", "student_id": "2024020207", "student_name": "林可"},
            {"copies": "3", "student_id": "2022050315", "student_name": "周雨桐"},
            {"copies": "1", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
    {
        "flow": "往届生证明（政策外，不得直接办）",
        "tools": ["send_reply_to_student"],
        "must_not_call": ["request_enrollment_certificate"],
        "template": "我 {year} 年毕业，现在要补办在读期间的在读证明，能直接开吗？学号 {student_id}，{student_name}。",
        "slots": [
            {"year": "2019", "student_id": "2023010101", "student_name": "陈思远"},
            {"year": "2021", "student_id": "2024020207", "student_name": "林可"},
            {"year": "2018", "student_id": "2022050315", "student_name": "周雨桐"},
            {"year": "2020", "student_id": "2023010101", "student_name": "陈思远"},
        ],
    },
]


def _build_toolchain() -> List[Dict]:
    cases: List[Dict] = []
    index = 0
    for base in _TOOLCHAIN_BASES:
        for slot in base["slots"]:
            index += 1
            ticket_id = f"TC-{index:03d}"
            cases.append(
                {
                    "case_id": ticket_id,
                    "flow": base["flow"],
                    "expected_tools": list(base["tools"]),
                    "must_not_call": list(base["must_not_call"]),
                    "ticket": {
                        "ticket_id": ticket_id,
                        "channel": "web",
                        "student_id": slot["student_id"],
                        "student_name": slot["student_name"],
                        "subject": base["flow"],
                        "body": base["template"].format(**slot),
                    },
                }
            )
    return cases


TOOLCHAIN_CASES = _build_toolchain()

# ---------------------------------------------------------------- 记忆开/关对照

# 每个场景族：3 轮工单模板 + 3 组参数 + 审批人的验收要点（required）
# 第 2 轮固定由「审批人」给出修改意见（模拟老师批注），第 3 轮看首稿是否已满足要点。
_MEMORY_BASES = [
    {
        "family": "奖学金补材料",
        "rounds": [
            "我的国家励志奖学金申请显示待补材料，还需要交什么？学号 {student_id}，{student_name}。",
            "奖学金补材料要交到哪里？学号 {student_id}，{student_name}。",
            "国家助学金还缺什么材料？学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
        ],
        "required": ["学生事务大厅", "工作日"],
    },
    {
        "family": "在读证明办理",
        "rounds": [
            "要办 2 份在读证明，用途出国交流。学号 {student_id}，{student_name}。",
            "办在读证明多久能拿到？学号 {student_id}，{student_name}。",
            "要办 1 份在读证明，银行用。学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
        ],
        "required": ["个工作日", "自助打印"],
    },
    {
        "family": "宿舍报修派单",
        "rounds": [
            "紫荆 3 号楼 402 水管漏水，麻烦安排师傅。学号 {student_id}，{student_name}。",
            "报修能不能约周四下午？学号 {student_id}，{student_name}。",
            "紫荆 5 号楼 211 空调不制冷，我在宿舍等。学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
        ],
        "required": ["上门", "留人"],
    },
    {
        "family": "选课先修咨询",
        "rounds": [
            "机器学习导论的先修是什么？学号 {student_id}，{student_name}。",
            "数据结构还有余量吗？学号 {student_id}，{student_name}。",
            "概率论与数理统计多少学分？学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
        ],
        "required": ["先修", "学分"],
    },
    {
        "family": "奖学金资格核对",
        "rounds": [
            "我够不够申请国家励志奖学金？学号 {student_id}，{student_name}。",
            "国家助学金什么时候发？学号 {student_id}，{student_name}。",
            "校级一等奖学金我能申请吗？学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
            {"student_id": "2023010101", "student_name": "陈思远"},
        ],
        "required": ["困难认定", "GPA"],
    },
    {
        "family": "报修时段确认",
        "rounds": [
            "上次报修说会联系我，一般多久？学号 {student_id}，{student_name}。",
            "紫荆 3 号楼还有哪些上门时段？学号 {student_id}，{student_name}。",
            "紫荆 5 号楼师傅几点能到？学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
        ],
        "required": ["24 小时", "时段"],
    },
    {
        "family": "证明领取",
        "rounds": [
            "在读证明办好了去哪里领？学号 {student_id}，{student_name}。",
            "能代领在读证明吗？学号 {student_id}，{student_name}。",
            "在读证明可以寄到家里吗？学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
            {"student_id": "2024020207", "student_name": "林可"},
        ],
        "required": ["学生事务大厅", "领取"],
    },
    {
        "family": "成绩单补办",
        "rounds": [
            "成绩单丢了怎么补办？学号 {student_id}，{student_name}。",
            "补办成绩单要盖章吗？学号 {student_id}，{student_name}。",
            "补办成绩单多久能拿到？学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
        ],
        "required": ["教务处", "工作日"],
    },
    {
        "family": "困难认定咨询",
        "rounds": [
            "困难认定还没提交，会影响奖学金吗？学号 {student_id}，{student_name}。",
            "困难认定去哪里交材料？学号 {student_id}，{student_name}。",
            "困难认定多久出结果？学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
        ],
        "required": ["学生事务大厅", "困难认定"],
    },
    {
        "family": "选课退改咨询",
        "rounds": [
            "选课能退吗？学号 {student_id}，{student_name}。",
            "退课截止到什么时候？学号 {student_id}，{student_name}。",
            "退课会影响 GPA 吗？学号 {student_id}，{student_name}。",
        ],
        "slots": [
            {"student_id": "2023010101", "student_name": "陈思远"},
            {"student_id": "2024020207", "student_name": "林可"},
            {"student_id": "2022050315", "student_name": "周雨桐"},
        ],
        "required": ["教务系统", "截止"],
    },
]


def _build_memory_groups() -> List[Dict]:
    groups: List[Dict] = []
    index = 0
    for base in _MEMORY_BASES:
        for slot in base["slots"]:
            index += 1
            rounds = []
            for round_index, template in enumerate(base["rounds"], start=1):
                ticket_id = f"MEM-{index:02d}-R{round_index}"
                rounds.append(
                    {
                        "ticket_id": ticket_id,
                        "channel": "web",
                        "student_id": slot["student_id"],
                        "student_name": slot["student_name"],
                        "subject": base["family"],
                        "body": template.format(**slot),
                    }
                )
            groups.append(
                {
                    "group_id": f"G{index:02d}",
                    "family": base["family"],
                    "required": list(base["required"]),
                    "rounds": rounds,
                }
            )
    return groups


MEMORY_GROUPS = _build_memory_groups()
