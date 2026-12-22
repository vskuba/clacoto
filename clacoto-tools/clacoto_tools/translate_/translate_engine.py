"""
The machine-translation engine of the `translate_` namespace: `translate_text` over Google.

Search: translate text with google translate, machine translation engine, translate a chunk under 5000 chars, translation with network error handling
Documentation: translate_proofread

This is the former `translator_/translator_.py`, consolidated into the one `translate_`
namespace beside the false-friend, review and fixes tools. The public name `translate_text`
is kept unchanged — it is imported widely by short name; the old module address
`translator_.translator_` (and the bare `translator.translator`) still answers through the
alias finder.

`deep_translator` (~25 MB RSS) stays out of module import: every pytest worker collects every
test file, and a top-level import would land in all of them. `translate_engine_lazy` ensures
the lazy `GoogleTranslator` global right before the call, so the body of `translate_text`
reads the name as it always has — and a test's monkeypatch of `GoogleTranslator` is kept.
"""
import functools

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# deep_translator at call time, not at import. The test's monkeypatch of `GoogleTranslator`
# is kept by ensure: a name already in the globals is never overwritten.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'GoogleTranslator': ('deep_translator', 'GoogleTranslator'),
})

from clacoto_tools.logging_.logging_ import logger_info


def translate_engine_lazy(fn):
    """Ensure the lazy GoogleTranslator global before the wrapped translation call.

    Search: ensure lazy google translator before call, decorator defers heavy import to call time

    The wrapped function reads `GoogleTranslator` as a module global; this decorator populates
    that global on first call (or keeps the stub a test has patched in) without touching the
    function's own body.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        _lazy('GoogleTranslator')
        return fn(*args, **kwargs)
    return wrapper


@translate_engine_lazy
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
