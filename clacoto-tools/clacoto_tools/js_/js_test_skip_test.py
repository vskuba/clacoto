"""Tests for finding skips in mocha/wdio: categories, nesting, justifications, conditions."""
import json
import textwrap

from pathlib import Path

from clacoto_tools.js_.js_test_skip import js_test_skip_format, js_test_skip_lint, js_test_skip_scan_text


def test_explicit_skip_reported_with_nesting_and_title(tmp_path):
    """An explicit `.skip` is found with its address, test name and nesting path through the suite tree."""
    found = _scan('''
        describe('Bin management', function () {
          describe('CRUD', function () {
            it.skip('Create a bin', async function () {
              expect(1).to.equal(1);
            });
          });
        });
    ''')

    assert [(one.line, one.kind, one.category) for one in found] == \
        [(3, 'it.skip', 'skip')]
    assert found[0].title == 'Create a bin'
    assert found[0].scope == 'describe "Bin management" › describe "CRUD"'


def test_skip_idioms_are_all_seen(tmp_path):
    """All test switch-off idioms: `.skip`, the bracket form, `x`-aliases, `this.skip`, `pending`."""
    found = _scan('''
        describe.skip('Suite one', function () {
            xit('legacy alias', function () {});
        });
        describe['skip']('Suite two', function () {});
        xdescribe('Legacy suite', function () {
            it('hooked', function () {
                this.skip();
                pending();
            });
        });
    ''')

    assert [one.kind for one in found] == \
        ['describe.skip', 'xit', "describe.skip", 'xdescribe', 'this.skip', 'pending']


def test_only_is_a_different_action(tmp_path):
    """Forgotten isolation is a separate category, not a skip: `.only`, `fit`, `fdescribe`."""
    found = _scan('''
        describe('A', function () {
            it.only('solo', function () {});
            fit('solo too', function () {});
        });
        fdescribe('solo suite', function () {});
    ''')

    assert [(one.kind, one.category, one.action) for one in found] == \
        [('it.only', 'only', 'only'), ('fit', 'only', 'only'), ('fdescribe', 'only', 'only')]


def test_note_tag_above_or_behind_counts(tmp_path):
    """A tagged justification — on the line above or at the tail of the same line; without a tag — not a justification."""
    found = _scan('''
        describe('A', function () {
            // @note API-123: the endpoint is down
            it.skip('above', function () {});
            it.skip('behind', function () {});   // @note see API-123
            // just a comment, no tag
            it.skip('untagged', function () {});
        });
    ''')

    assert [one.noted for one in found] == [True, True, False]
    assert found[2].comment != '' and found[2].note == ''


def test_note_tag_is_configurable(tmp_path):
    """The tag is configurable, and `require_tag=False` counts any nearby comment as a justification."""
    text = '''
        describe('A', function () {
            // @todo wait for the release
            it.skip('tagged other way', function () {});
            // a plain note
            it.skip('no tag', function () {});
        });
    '''

    assert [one.noted for one in _scan(text, note_tags=('@todo',))] == [True, False]
    assert [one.noted for one in _scan(text, note_tags=(), require_tag=False)] == [True, True]


def test_conditional_skips_are_their_own_category():
    """Switched off by a condition — category `conditional`: a ternary on the weekday, `&&` with the environment, an `if` block."""
    found = _scan('''
        const session = agent();
        (isItSaturday ? describe : describe.skip)('Check Bin management', function () {
            it('login', function () {});
        });
        describe('Env conditional', function () {
            before(function () {
                config.env === constants.ENV.prod && this.skip();
            });
            it('date conditional', function () {
                if (new Date().getDay() === 0) {
                    this.skip();
                }
            });
        });
    ''')

    assert [(one.kind, one.category) for one in found] == \
        [('describe.skip', 'conditional'), ('this.skip', 'conditional'),
         ('this.skip', 'conditional')]
    assert found[0].by == 'date' and 'isItSaturday' in found[0].gate
    assert found[1].by == 'env'
    assert found[2].by == 'date'
    assert found[0].title == 'Check Bin management'
    assert found[2].scope.startswith('describe "Env conditional"')


def test_strings_and_comments_hide_nothing_but_do_hide_themselves():
    """`.skip` in a string, in a comment, and in a regex never becomes a finding; quotes and `//` are parsed out."""
    found = _scan('''
        describe('A', function () {
            const label = 'it.skip kept until the fix';
            const re = /it\\.skip/;
            // it.skip('dead', function () {});
            /* it.skip('and this one', function () {}); */
            it('live', function () { expect(label).to.match(re); });
        });
    ''')

    assert found == []


def test_lint_counts_and_violations(tmp_path):
    """`lint` gives numbers by category and a list of violations naming the rule."""
    _spec(tmp_path, 'a.spec.js', '''
        describe('A', function () {
            it.skip('no note', function () {});
            // @note waiting for the API
            it.skip('noted', function () {});
            it.only('forgotten', function () {});
        });
    ''')
    report = js_test_skip_lint(tmp_path)

    assert report['counts']['skip'] == 2 and report['counts']['noted'] == 1
    assert report['counts']['missing_note'] == 1 and report['counts']['only'] == 1
    assert report['counts']['files'] == 1
    assert [one['why'] for one in report['violations']] == ['missing_note', 'only']


def test_which_rules_fail_is_configurable(tmp_path):
    """The set of rules that fail the exit code is configurable: `conditional` stays quiet by default."""
    _spec(tmp_path, 'conditional.spec.js', '''
        (isItSaturday ? describe : describe.skip)('Conditional', function () {
            it('a', function () {});
        });
    ''')

    assert js_test_skip_lint(tmp_path)['violations'] == []
    assert [one['why'] for one in js_test_skip_lint(tmp_path, fail_on=('conditional',))
            ['violations']] == ['conditional']
    assert js_test_skip_lint(tmp_path, fail_on=('skip',))['violations'][0]['why'] == 'skip'


def test_service_and_copy_folders_are_not_scanned(tmp_path):
    """Tree copies inside the repository and service directories do not double the numbers."""
    _spec(tmp_path / 'specs', 'a.spec.js', "describe.skip('A', function () {});")
    _spec(tmp_path / '.claude' / 'worktrees' / 'copy', 'a.spec.js',
          "describe.skip('A', function () {});")
    _spec(tmp_path / 'node_modules' / 'pkg', 'a.spec.js', "describe.skip('A', function () {});")

    assert len(js_test_skip_lint(tmp_path)['findings']) == 1


def test_single_file_and_json_shape(tmp_path):
    """A single file on input works, and the report serializes to JSON without extra effort."""
    spec = _spec(tmp_path, 'one.spec.js', "it(`CASE-1 ${'deposit'}`, function () {});\n"
                                          "it.skip('CASE-2 deposit', function () {});")

    report = js_test_skip_lint(spec)
    assert report['counts']['findings'] == 1
    assert report['findings'][0]['title'] == 'CASE-2 deposit'
    assert 'category' in json.loads(json.dumps(report))['findings'][0]


def test_format_digest_is_readable_and_names_what_is_missing(tmp_path):
    """The digest: numbers by category, a finding's address, and what it lacks."""
    _spec(tmp_path, 'a.spec.js', "describe('A', function () {\n"
                                "    it.skip('B', function () {});\n});")
    digest = js_test_skip_format(js_test_skip_lint(tmp_path))

    assert 'skip:         1' in digest and 'without 1' in digest
    assert 'violations:   1' in digest
    assert 'a.spec.js' in digest and '"B"' in digest and 'no note' in digest


def test_clean_tree_reports_nothing(tmp_path):
    """A clean tree: the report says so directly, no violations."""
    _spec(tmp_path, 'ok.spec.js', "describe('A', function () {\n"
                                 "    it('B', function () { expect(1).to.equal(1); });\n});")
    report = js_test_skip_lint(tmp_path)

    assert report['findings'] == [] and report['violations'] == []
    assert 'No skips found.' in js_test_skip_format(report)


# ── implementation details ──

def _scan(text, **kwargs):
    """Findings over a spec's text: the text comes as is, indentation is stripped."""
    return js_test_skip_scan_text(textwrap.dedent(text).lstrip('\n'), path='a.spec.js',
                                  **kwargs)


def _spec(where, name, body):
    """A spec file on disk; directories are created along the path."""
    (where).mkdir(parents=True, exist_ok=True)
    path = Path(where) / name
    path.write_text(textwrap.dedent(body), encoding='utf-8')
    return path
