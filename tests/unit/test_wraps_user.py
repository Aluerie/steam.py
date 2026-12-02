from steam.user import User, WrapsUser


def test_subclass_after_reading_annotations():
    # Python 3.14+ caches the annotations in the class' __dict__ on first access
    assert User.__annotations__ is not None

    class Member(WrapsUser):
        __slots__ = ()

    assert Member.add is User.add
