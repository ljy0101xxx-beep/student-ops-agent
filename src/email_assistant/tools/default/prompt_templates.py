"""Tool prompt templates for the email assistant."""

# Standard tool descriptions for insertion into prompts
STANDARD_TOOLS_PROMPT = """
1. triage_email(ignore, notify, respond) - Triage emails into one of three categories
2. write_email(to, subject, content) - Send emails to specified recipients
3. schedule_meeting(attendees, subject, duration_minutes, preferred_day, start_time) - Schedule calendar meetings where preferred_day is a datetime object
4. check_calendar_availability(day) - Check available time slots for a given day
5. Done - E-mail has been sent
"""

# Tool descriptions for HITL workflow
HITL_TOOLS_PROMPT = """
1. write_email(to, subject, content) - Send emails to specified recipients
2. schedule_meeting(attendees, subject, duration_minutes, preferred_day, start_time) - Schedule calendar meetings where preferred_day is a datetime object
3. check_calendar_availability(day) - Check available time slots for a given day
4. Question(content) - Ask the user any follow-up questions
5. Done - E-mail has been sent
"""

# Tool descriptions for HITL with memory workflow
# Note: Additional memory specific tools could be added here 
HITL_MEMORY_TOOLS_PROMPT = """
1. write_email(to, subject, content) - Send emails to specified recipients
2. schedule_meeting(attendees, subject, duration_minutes, preferred_day, start_time) - Schedule calendar meetings where preferred_day is a datetime object
3. check_calendar_availability(day) - Check available time slots for a given day
4. Question(content) - Ask the user any follow-up questions
5. Done - E-mail has been sent
"""

# Tool descriptions for agent workflow without triage
AGENT_TOOLS_PROMPT = """
1. write_email(to, subject, content) - Send emails to specified recipients
2. schedule_meeting(attendees, subject, duration_minutes, preferred_day, start_time) - Schedule calendar meetings where preferred_day is a datetime object
3. check_calendar_availability(day) - Check available time slots for a given day
4. Done - E-mail has been sent
"""

# 学生事务工单工具说明（只读 / 有副作用分开标注，方便模型理解为什么要审批）
STUDENT_OPS_TOOLS_PROMPT = """
只读工具（可直接调用，不需要审批）：
1. get_student_profile(student_id) - 查学籍档案：学院、年级、GPA、已修课程、奖助记录、困难认定状态
2. get_application_status(student_id, application_id) - 查奖助/证明类申请进度与缺件清单
3. query_course_catalog(keyword, term) - 查课程：学分、先修要求、余量、上课时间、任课教师
4. list_repair_slots(building) - 查某宿舍楼可预约的上门维修时段

有副作用工具（写操作，会先提交给教务老师审批，审批通过后才真正执行）：
5. submit_scholarship_application(student_id, scholarship_code, statement, attachment_ids) - 提交奖学金申请
6. request_enrollment_certificate(student_id, purpose, copies, delivery_method) - 提交在读证明办理
7. create_repair_ticket(student_id, building, room, category, description, preferred_slot) - 创建宿舍报修单
8. send_reply_to_student(ticket_id, to, subject, content) - 把答复发给学生

流程控制：
9. Question(content) - 向教务老师提问（政策口径、材料是否有效）
10. Done(done) - 工单处理完成
"""