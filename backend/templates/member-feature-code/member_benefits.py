"""Small, deterministic fixture for the course coding scenario."""


def available_benefits(member_level: str) -> list[str]:
    if member_level == "pro":
        return ["全部课程", "学习路径", "专属答疑"]
    if member_level == "basic":
        return ["基础课程", "学习路径"]
    return []
