from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from ecc_brain.review import Finished, model_reviewer

FAKE = "Zx9" + "q7Lm2" * 5


def review(answer, **kw):
    seen = []

    class Model(GenericFakeChatModel):
        def _generate(self, messages, *args, **kwargs):
            seen.append(messages[0].content)
            return super()._generate(messages, *args, **kwargs)

    reviewer = model_reviewer(Model(messages=iter([AIMessage(content=answer)])), callbacks=[])
    done = {"task": "fix page()", "patch": "+x", "files": {"a.py": "def page(): ..."}} | kw
    return reviewer(Finished(**done)), seen[0]


def test_none_means_no_doubts():
    assert [review(a)[0] for a in ("NONE", "none.", " **NONE** ")] == ["", "", ""]


def test_faults_come_back_as_written():
    fault = "page([1, 2], 1, 2) returns [], should return [1, 2]"
    assert review(fault)[0] == fault


def test_the_reviewer_sees_task_files_and_changes_but_no_keys():
    _, prompt = review("NONE", patch=f"+API_KEY={FAKE}")
    assert "fix page()" in prompt and "def page()" in prompt
    assert FAKE not in prompt


def test_the_reviewer_checks_that_lessons_were_followed():
    lesson = "add new functions to __all__"
    assert lesson in review("NONE", lessons=[lesson])[1]
    assert "earlier tasks" not in review("NONE")[1]
