from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MockEventFixture:
    fixture_id: str
    chat_id: str
    thread_id: str
    sender_id: str
    default_text: str
    mentioned: bool = False
    direct_message: bool = False
    urgent_signal: bool = False
    ignored: bool = False
    ignore_reason: str | None = None


MOCK_EVENT_FIXTURES = {
    item.fixture_id: item
    for item in (
        MockEventFixture(
            fixture_id="member-outage",
            chat_id="support-room",
            thread_id="member-renewal-alert",
            sender_id="employee-lin",
            default_text="会员到期提醒没有发送，请排查。",
            mentioned=True,
        ),
        MockEventFixture(
            fixture_id="member-followup",
            chat_id="support-room",
            thread_id="member-renewal-alert",
            sender_id="employee-zhao",
            default_text="补充复现步骤：使用到期前 7 天的测试会员。",
            mentioned=True,
        ),
        MockEventFixture(
            fixture_id="member-material",
            chat_id="support-room",
            thread_id="member-renewal-alert",
            sender_id="employee-lin",
            default_text="受控测试资料引用：criteria_id=C1。",
            mentioned=True,
        ),
        MockEventFixture(
            fixture_id="simple-ack",
            chat_id="support-room",
            thread_id="member-renewal-alert",
            sender_id="employee-ack",
            default_text="收到，谢谢。",
            ignored=True,
            ignore_reason="简单应答，无需分析。",
        ),
        MockEventFixture(
            fixture_id="urgent-direct",
            chat_id="direct-boss",
            thread_id="direct-urgent",
            sender_id="employee-boss",
            default_text="紧急：会员到期提醒没有发送，请立即排查。",
            direct_message=True,
            urgent_signal=True,
        ),
        MockEventFixture(
            fixture_id="group-urgent",
            chat_id="company-lounge",
            thread_id="lounge-urgent",
            sender_id="employee-other",
            default_text="紧急！大家午休后看一下公告。",
            urgent_signal=True,
            ignored=False,
        ),
        MockEventFixture(
            fixture_id="existing-task-link",
            chat_id="support-room",
            thread_id="member-renewal-alert",
            sender_id="employee-lin",
            default_text="这个已有任务在跟进，请关联现有工作。",
            mentioned=True,
        ),
        MockEventFixture(
            fixture_id="compensation-question",
            chat_id="support-room",
            thread_id="member-compensation",
            sender_id="employee-zhao",
            default_text="要不要给受影响会员补偿？",
            mentioned=True,
        ),
        MockEventFixture(
            fixture_id="mock-noise",
            chat_id="company-lounge",
            thread_id="lounge-noise",
            sender_id="mock-bot",
            default_text="会议室预订机器人：11:30 提醒。",
            ignored=True,
            ignore_reason="服务端登记的 Mock 噪声。",
        ),
    )
}

INBOX_PROCESSOR_VERSION = "mock-inbox-super-v2"
