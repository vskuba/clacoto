"""A journal of the page's changes: what the scripts changed and what of it is visible on screen.

Search: journal of page changes by scripts, what changed after each step and is it visible, layout facts over time
Documentation: web_watch

`web_probe`/`web_drive_page` give the node's attribute, and a person reads the `hidden`
attribute as "hidden"… yet the attribute hides the node only when its `display` is not
overridden by an author rule: `.ds-thumbs { display: grid }` is a fence for the attribute,
and the "hidden" grid still stands on screen as the fourth block. The attribute is intent,
the layout is fact. This tool gives the fact: visibility by `display`/`visibility` along the
whole chain of ancestors with the culprit in the text, and which of the node's attributes a
step changed (a MutationObserver trap with the old value).

The rakes that keep this from being a one-liner:
* you must read `getComputedStyle` over the ancestors, not `.hidden`: a rule with `display`
  overrides the attribute, and a probe trusting the attribute "does not see" the highlight
  and "does see" the hidden thing;
* a step runs as the body of an async function and sees the shell's `wait(fn, ms, base)` —
  switching a tab and waiting out the repaint can be done by the step itself;
* the observer is hung on the watched node itself and catches only its attributes: hiding by
  an ancestor does not show up in the entry — which is why an entry always carries the fact
  of visibility.
"""
import argparse
import json

from clacoto_tools.web_.web_drive_page import web_drive_page


def web_watch(src, watch, steps=(), *, login=None, init=None, chrome='',
              size=()) -> dict:
    """What the page's scripts changed and what is visible after each step — the layout's fact.

    Search: what the page scripts changed per step, visible layout changes of a live page, watch the page and log its facts, layout shift and element positions over time

    Args:
        src: the URL of a live page (the shell of `web_drive_page`: login from `.env`,
            the page module, `wait`).
        watch: the lists of CSS selectors to watch.
        steps: a list of steps `{'step': caption, 'js': code}`: the code runs as the body of
            an async function after the previous step (it sees `wait`, `q` — itself).
        login/init/chrome/size: as in `web_drive_page`.

    Returns:
        {'before': {selector: {'visible', 'why'}}, 'steps': [{'step',
        'changes': [{'selector', 'attribute', 'was', 'now'}], 'visible':
        {selector: {'visible', 'why'}}}]}. `visible` — the layout's fact
        (display/visibility over the ancestors, height), `why` — the culprit when the fact
        is missing for the attribute: the rule that overrode `hidden` is named right there.

    ⚠ The answer's keys — in Latin (the rule `rule/code_latin.md`, §1), including the nested
    JS: before the translation they were Russian, and code that read the Russian keys is
    obliged to move to the Latin ones.
    """
    blocks = []
    for step in steps:
        blocks.append('log.length = 0; %s;\nsteps.push({step: %s, changes: '
                      'log.slice(), visible: sum()});'
                      % (step['js'], json.dumps(step.get('step', ''),
                                                ensure_ascii=False)))
    body = """
const q = s => document.querySelector(s);
const fact = s => { const n = q(s); if (!n) return {visible: false, why: 'no node'};
    for (let e = n; e && e !== document.documentElement; e = e.parentElement) {
        const cs = getComputedStyle(e);
        if (cs.display === 'none' || cs.visibility === 'hidden')
            return {visible: false,
                    why: (e.id ? '#' + e.id : e.tagName.toLowerCase()) + ': ' + cs.display}; }
    const r = n.getBoundingClientRect();
    return {visible: r.height > 0, why: r.height > 0 && n.hasAttribute('hidden')
        ? 'the hidden attribute is there, but the display rule:' + getComputedStyle(n).display
          + ' overrides it' : ''}; };
const sel = %(watch)s;
const log = [];
sel.forEach(s => { const n = q(s); if (!n) return;
    new MutationObserver(rs => rs.forEach(r => log.push({selector: s,
        attribute: r.attributeName, was: r.oldValue, now: n.getAttribute(r.attributeName)})))
        .observe(n, {attributes: true, attributeOldValue: true}); });
const sum = () => Object.fromEntries(sel.map(s => [s, fact(s)]));
const before = sum();
const steps = [];
%(steps)s
return {before, steps};
""" % {'watch': json.dumps(list(watch), ensure_ascii=False),
       'steps': '\n'.join(blocks)}
    return web_drive_page(src, body, login=login, init=init, chrome=chrome,
                          size=size)['value']


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='A journal of the changes in a page: what the scripts changed and what '
                    'is visible after each step (a layout fact, not the attribute).')
    ap.add_argument('url', help='the address of a live page')
    ap.add_argument('--watch', action='append', required=True, metavar='CSS',
                    help='a selector to watch, repeat')
    ap.add_argument('--step', action='append', default=[], metavar='JS',
                    help='a step (the body of async), repeat in order')
    ap.add_argument('--init', default='',
                    help='the initialization module "file|name|argument"; empty — auto-find')
    ns = ap.parse_args()
    and_init = {}
    if ns.init:
        parts = ns.init.split('|', 2)
        if len(parts) < 2:
            ap.error('--init: need "file|name" or "file|name|argument"')
        and_init = ({'file': parts[0], 'name': parts[1]} if len(parts) < 3 else
                    {'file': parts[0], 'name': parts[1], 'argument': parts[2]})
    out = web_watch(ns.url, ns.watch, [{'step': j, 'js': j} for j in ns.step],
                    init=and_init or None)
    print(json.dumps(out, ensure_ascii=False, indent=1))
