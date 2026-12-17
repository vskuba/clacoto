"""
The machine-translation engine of the `translate_` namespace: `translate_text` over Google.

Search: translate text with google translate, machine translation engine, translate a chunk under 5000 chars, translation with network error handling

This is the former `translator_/translator_.py`, consolidated into the one `translate_`
namespace beside the false-friend, review and fixes tools. The public name `translate_text`
is kept unchanged — it is imported widely by short name; the old module address
`translator_.translator_` (and the bare `translator.translator`) still answers through the
alias finder.
"""
from deep_translator import GoogleTranslator

from clacoto.logging_.logging_ import logger_info


def translate_text(text, target='ru'):
    """
        Translates text, minding Google limits (up to 5000 characters)
        and possible network errors.

        Search: translate text with google translate, translate a chunk under 5000 chars, machine translation with network error handling

        """
    if not text or text.isspace():
        return text

    try:
        # GoogleTranslator has a limit of about 5000 characters per request.
        # If the text is large, deep_translator may error out or trim it.
        translator = GoogleTranslator(source='auto', target=target)

        # If the text is VERY large, use the built-in translate_batch or split it ourselves
        if len(text) > 4500:
            # cut the text along lines so as not to break sentences
            lines = text.split('\n')
            return translator.translate_batch(lines)

        return translator.translate(text)

    except Exception as e:
        logger_info(f"translation error: {e}")
        return f"[Error Translate]: {text}"
