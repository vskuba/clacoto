import speech_recognition as sr

from speech_recognition import Recognizer


def microphone_create_microphone() -> Recognizer:
    """Create and return a microphone object for listening to sounds.

    Search: open the microphone for listening, get a microphone object, start listening to sound
    """
    recognizer = sr.Recognizer()  # set up the microphone
    recognizer.energy_threshold = 1000  # sensitivity threshold (can be tuned)
    recognizer.dynamic_energy_threshold = True
    return recognizer
