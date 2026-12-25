__all__ = ["shout", "initials"]


def shout(text):
    return text.upper()


def initials(name):
    return ''.join(word[0].upper() for word in name.split())
