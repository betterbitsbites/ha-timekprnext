from tk_protocol import topics


def test_usage_topic_roundtrip():
    assert topics.parse_usage_topic(topics.usage("pc1", "kid-a")) == ("pc1", "kid-a")


def test_topic_shapes():
    assert topics.usage("pc1", "kid-a") == "timekpr/pc1/kid-a/usage"
    assert topics.remaining("kid-a") == "timekpr/kid-a/remaining"
    assert topics.settings("kid-a") == "timekpr/kid-a/settings"
    assert topics.status("pc1") == "timekpr/pc1/status"
    assert topics.event("pc1", "kid-a") == "timekpr/pc1/kid-a/event"
    assert topics.cmd("kid-a") == "timekpr/kid-a/cmd"


def test_parse_usage_topic_rejects_other_topics():
    assert topics.parse_usage_topic("timekpr/kid-a/remaining") is None
    assert topics.parse_usage_topic("timekpr/pc1/kid-a/event") is None
    assert topics.parse_usage_topic("other/pc1/kid-a/usage") is None


def test_sessions_and_action_topics():
    assert topics.sessions("pc1", "kid-a") == "timekpr/pc1/kid-a/sessions"
    assert topics.action("kid-a") == "timekpr/kid-a/action"
    assert topics.parse_sessions_topic(topics.sessions("pc1", "kid-a")) == ("pc1", "kid-a")
    assert topics.parse_sessions_topic("timekpr/pc1/kid-a/usage") is None
    assert topics.parse_sessions_topic("timekpr/pc1//sessions") is None


def test_applied_topic_roundtrip():
    assert topics.applied("pc1", "kid-a") == "timekpr/pc1/kid-a/applied"
    assert topics.parse_applied_topic(topics.applied("pc1", "kid-a")) == ("pc1", "kid-a")
    assert topics.parse_applied_topic("timekpr/pc1/kid-a/usage") is None
    assert topics.parse_applied_topic("timekpr//kid-a/applied") is None


def test_parse_status_topic():
    assert topics.parse_status_topic(topics.status("pc1")) == "pc1"
    assert topics.parse_status_topic("timekpr/_budget/status") is None
    assert topics.parse_status_topic("timekpr//status") is None
    assert topics.parse_status_topic("timekpr/pc1/kid-a/status") is None
    assert topics.parse_status_topic("other/pc1/status") is None


def test_screenshot_topics():
    assert topics.screenshot_take("pc1", "kid-a") == "timekpr/pc1/kid-a/screenshot/take"
    assert topics.screenshot("pc1", "kid-a") == "timekpr/pc1/kid-a/screenshot"
    assert topics.screenshot_image("kid-a") == "timekpr/kid-a/screenshot/image"
    assert topics.screenshot_status("kid-a") == "timekpr/kid-a/screenshot/status"
    assert topics.parse_screenshot_topic("timekpr/pc1/kid-a/screenshot") == ("pc1", "kid-a")
    assert topics.parse_screenshot_topic("timekpr/pc1/kid-a/screenshot/take") is None
    assert topics.parse_screenshot_topic("other/pc1/kid-a/screenshot") is None
    assert topics.parse_screenshot_topic("timekpr//kid-a/screenshot") is None


def test_version_topic():
    assert topics.version("pc1") == "timekpr/pc1/version"
    assert topics.parse_version_topic("timekpr/pc1/version") == "pc1"
    assert topics.parse_version_topic("timekpr/pc1/status") is None
    assert topics.parse_version_topic("timekpr//version") is None
    assert topics.parse_version_topic("timekpr/pc1/kid-a/version") is None


def test_agent_update_topics():
    assert topics.agent_update("pc1") == "timekpr/pc1/update"
    assert topics.agent_update_result("pc1") == "timekpr/pc1/update/result"
    assert topics.parse_agent_update_result_topic("timekpr/pc1/update/result") == "pc1"
    assert topics.parse_agent_update_result_topic("timekpr/pc1/kid-a/result") is None
    assert topics.parse_agent_update_result_topic("timekpr//update/result") is None


def test_unmatched_topic_roundtrip():
    assert topics.unmatched("pc1", "kid-a") == "timekpr/pc1/kid-a/unmatched"
    assert topics.parse_unmatched_topic("timekpr/pc1/kid-a/unmatched") == ("pc1", "kid-a")
    assert topics.parse_unmatched_topic("timekpr/pc1/kid-a/sessions") is None
    assert topics.parse_unmatched_topic("timekpr//kid-a/unmatched") is None
