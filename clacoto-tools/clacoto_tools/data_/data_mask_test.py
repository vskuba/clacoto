"""Tests for secret masking in JSON dumps and artifact sweep."""
from clacoto_tools.data_.data_mask import (data_mask_json, data_mask_sweep, data_mask_sweep_text,
                             data_mask_values)


def test_data_mask_json_camel_case_key_masked():
    """A camelCase key from the list is masked: the comparison is case-insensitive."""
    masked, err = data_mask_json({'cardExpireDate': '3024'})
    assert err is None
    assert masked['cardExpireDate'] == '****'


def test_data_mask_json_oauth_tokens_masked():
    """OAuth response (GraphQL `PspToken`): access/refresh tokens and password do not leak out."""
    dump = {'data': {'PspToken': {'accessToken': 'e56a7a3c28230bafc6712e7b4641cc3f',
                                  'refreshToken': 'a6f71ad03a278acbcbb9ece6b795c1c0',
                                  'expiresIn': 3600, 'tokenType': 'bearer'}},
            'login': {'password': 'hunter22', 'access_token': 'abcdef0123456789'}}
    masked, err = data_mask_json(dump)
    assert err is None
    token = masked['data']['PspToken']
    assert set(token['accessToken']) == {'*'}
    assert set(token['refreshToken']) == {'*'}
    assert token['expiresIn'] == 3600 and token['tokenType'] == 'bearer'
    assert set(masked['login']['password']) == {'*'}
    assert set(masked['login']['access_token']) == {'*'}


def test_data_mask_json_plain_fields_untouched():
    """Ordinary fields are untouched: the mask cuts secrets, not everything."""
    masked, err = data_mask_json({'alias': 'Provider', 'status': 'PENDING', 'amount': 200})
    assert err is None
    assert masked == {'alias': 'Provider', 'status': 'PENDING', 'amount': 200}


def test_data_mask_json_short_key_names_masked():
    """`token`/`api_token`/`encryption_key`/`signature` from environment configs are masked."""
    masked, err = data_mask_json({'token': 't' * 24, 'api_token': 'a' * 16,
                                  'ENCRYPTION_KEY': 'k' * 12, 'Signature': 's' * 32,
                                  'login': 'ops@example.test'})
    assert err is None
    for key in ('token', 'api_token', 'ENCRYPTION_KEY', 'Signature'):
        assert set(masked[key]) == {'*'}
    assert masked['login'] == 'ops@example.test'


def test_sweep_text_finds_and_truncates_value():
    hits, err = data_mask_sweep_text('x deadbeefcafe1234 y deadbeefcafe1234 z',
                                     ['deadbeefcafe1234', 'clean'])
    assert err is None
    assert hits == [{'value': 'deadbeefca', 'count': 2}]   # only the prefix goes out


def test_sweep_text_empty_values_is_error():
    hits, err = data_mask_sweep_text('anything', [])
    assert hits is None and 'empty' in err


def test_sweep_files_and_trees(tmp_path):
    (tmp_path / 'card.json').write_text('{"note": "deadbeefcafe1234"}', encoding='utf-8')
    nested = tmp_path / 'out'
    nested.mkdir()
    (nested / 'page.html').write_text('<p>tidy</p>', encoding='utf-8')
    got, err = data_mask_sweep([str(tmp_path)], ['deadbeefcafe1234', 'clean'])
    assert err is None and got['scanned'] == 2
    assert got['hits'] == [{'value': 'deadbeefca', 'count': 1, 'file': str(tmp_path / 'card.json')}]
    # the same file named both directly and via its directory is scanned once
    got2, _ = data_mask_sweep([str(tmp_path / 'card.json'), str(tmp_path)], ['deadbeefcafe1234'])
    assert len(got2['hits']) == 1 and got2['scanned'] == 2


def test_sweep_pdf_reader_or_raw_bytes(tmp_path):
    """The PDF branch of the sweep: with a `reader` the caller's text is scanned (the value
    lives only in the reader's answer); without one the file is read as raw bytes."""
    pdf = tmp_path / 'report.pdf'
    pdf.write_bytes(b'%PDF-1.4 raw bytes only\n')
    got, err = data_mask_sweep([str(pdf)], ['deadbeefcafe1234'],
                               reader=lambda path: 'the reader sees deadbeefcafe1234')
    assert err is None and got['scanned'] == 1
    assert got['hits'] == [{'value': 'deadbeefca', 'count': 1, 'file': str(pdf)}]
    got2, _ = data_mask_sweep([str(pdf)], ['deadbeefcafe1234'])   # no reader — raw bytes
    assert got2['hits'] == [] and got2['scanned'] == 1


def test_data_mask_values_file_or_list(tmp_path):
    f = tmp_path / 'values.txt'
    f.write_text('["one", "two"]\n', encoding='utf-8')
    assert data_mask_values(str(f)) == (['one', 'two'], None)
    f.write_text('one\ntwo\n\n', encoding='utf-8')
    assert data_mask_values(str(f)) == (['one', 'two'], None)
    assert data_mask_values([])[1] is not None
