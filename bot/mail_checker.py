from __future__ import annotations

import html
import logging
import re
import io

import requests
import urllib3
import xml.etree.ElementTree as ET

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)

BASE_URL = "https://student.bmstu.ru"

# Сентинел: сервер явно отклонил логин (неверные данные), не сетевая ошибка
AUTH_FAILED = object()


def _strip_html(raw: str) -> str:
    text = re.sub(r'<br\s*/?>', '\n', raw, flags=re.IGNORECASE)
    text = re.sub(r'<p[^>]*>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</p>', '', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', '', text)
    text = html.unescape(text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _format_date(raw: str) -> str:
    try:
        raw = raw.replace('Z', '')
        date_part, time_part = raw.split('T')
        year, month, day = date_part[:4], date_part[4:6], date_part[6:8]
        hour, minute = time_part[:2], time_part[2:4]
        return f'{day}.{month}.{year} {hour}:{minute}'
    except Exception:
        return raw


def _make_session() -> requests.Session:
    s = requests.Session()
    s.verify = False
    return s


def _login(session: requests.Session, login: str, password: str) -> tuple[str, str] | None:
    """Возвращает (url_id, real_name), None если сервер отклонил логин, или пробрасывает исключение при сетевой ошибке."""
    username = login.split('@')[0]
    r = session.post(
        f'{BASE_URL}/XIMSSLogin/',
        data={
            'errorAsXML': '1',
            'EnableUseCookie': '1',
            'x2auth': '1',
            'canUpdatePwd': '1',
            'version': '6.1',
            'userName': username,
            'password': password,
        },
        timeout=15,
    )
    root = ET.fromstring(r.text)
    session_el = root.find('session')
    if session_el is None:
        error = root.find('response')
        err_text = error.attrib.get('errorText', 'unknown') if error is not None else 'нет сессии'
        logger.warning("XIMSS login failed для %s: %s", login, err_text)
        return None
    return session_el.attrib['urlID'], session_el.attrib.get('realName', '')


def _logout(session: requests.Session, url_id: str) -> None:
    try:
        session.post(
            f'{BASE_URL}/Session/{url_id}/sync?reqSeq=999&syncAsync=1&random=999',
            data='<XIMSS><bye id="1"/></XIMSS>',
            headers={'Content-Type': 'text/xml'},
            verify=False,
            timeout=10,
        )
    except Exception:
        pass


def _ximss(session: requests.Session, url_id: str, seq: int, xml_body: str) -> str | None:
    try:
        r = session.post(
            f'{BASE_URL}/Session/{url_id}/sync?reqSeq={seq}&random={seq}',
            data=f'<XIMSS>{xml_body}</XIMSS>',
            headers={'Content-Type': 'text/xml'},
            timeout=20,
        )
        if '<XIMSS>' not in r.text and 'XIMSSLogin' in r.text:
            return None
        return r.text
    except Exception:
        logger.exception("Ошибка XIMSS-запроса")
        return None


def test_connection(login: str, password: str) -> tuple[bool, str]:
    """Возвращает (True, ФИО) или (False, текст_ошибки)."""
    s = _make_session()
    try:
        result = _login(s, login, password)
        if result is None:
            return False, 'Неверный логин или пароль. Проверь данные и попробуй снова.'
        url_id, real_name = result
        _logout(s, url_id)
        return True, real_name
    except Exception:
        logger.exception('Ошибка при проверке подключения для %s', login)
        return False, 'Ошибка подключения. Попробуй позже.'


def _fetch_max_uid_from_session(session: requests.Session, url_id: str) -> int:
    """Возвращает UID последнего письма в INBOX одним запросом, или 0 если ящик пуст."""
    seq = 1
    open_resp = _ximss(session, url_id, seq, (
        '<folderOpen mailbox="INBOX" sortField="INTERNALDATE" sortOrder="asc" '
        'folder="INBOX-MM-1" id="1">'
        '<field>FLAGS</field>'
        '</folderOpen>'
    ))
    seq += 1
    if not open_resp:
        return 0

    total = 0
    try:
        root = ET.fromstring(open_resp)
        folder_info = root.find('folderReport')
        if folder_info is not None:
            total = int(folder_info.attrib.get('messages', '0'))
    except Exception:
        return 0

    if total == 0:
        return 0

    last_idx = total - 1
    resp = _ximss(session, url_id, seq,
        f'<folderBrowse folder="INBOX-MM-1" id="{seq}">'
        f'<index from="{last_idx}" till="{last_idx}"/>'
        f'</folderBrowse>'
    )
    if not resp or not resp.strip():
        return 0

    try:
        root = ET.fromstring(resp)
        reports = root.findall('folderReport')
        if reports:
            uid_str = reports[-1].attrib.get('UID')
            return int(uid_str) if uid_str else 0
    except Exception:
        pass
    return 0


def fetch_max_uid(login: str, password: str) -> int | None:
    """
    Логинится, получает UID последнего письма в INBOX и выходит.
    Возвращает UID (0 если ящик пуст) или None при ошибке соединения.
    """
    session = _make_session()
    try:
        login_result = _login(session, login, password)
    except Exception:
        logger.exception("Ошибка соединения при fetch_max_uid для %s", login)
        return None
    if login_result is None:
        return None
    url_id, _ = login_result
    try:
        return _fetch_max_uid_from_session(session, url_id)
    except Exception:
        logger.exception("Ошибка при получении max_uid для %s", login)
        return 0
    finally:
        _logout(session, url_id)


def _fetch_all_reports(session: requests.Session, url_id: str) -> list[dict] | None:
    seq = 1

    open_resp = _ximss(session, url_id, seq, (
        '<folderOpen mailbox="INBOX" sortField="INTERNALDATE" sortOrder="asc" '
        'folder="INBOX-MM-1" id="1">'
        '<field>FLAGS</field>'
        '<field>E-From</field>'
        '<field>Subject</field>'
        '<field>INTERNALDATE</field>'
        '</folderOpen>'
    ))
    seq += 1

    if open_resp is None:
        return None

    total = 200
    try:
        root = ET.fromstring(open_resp)
        folder_info = root.find('folderReport')
        if folder_info is not None:
            total = int(folder_info.attrib.get('messages', '200'))
    except Exception:
        pass

    all_reports = []
    batch = 100

    for start in range(0, total, batch):
        end = min(start + batch - 1, total - 1)
        resp = _ximss(session, url_id, seq,
            f'<folderBrowse folder="INBOX-MM-1" id="{seq}">'
            f'<index from="{start}" till="{end}"/>'
            f'</folderBrowse>'
        )
        seq += 1

        if resp is None:
            return None

        if not resp.strip():
            logger.warning("Пустой ответ сервера для батча from=%d, пропускаем", start)
            continue

        try:
            root = ET.fromstring(resp)
            for report in root.findall('folderReport'):
                uid_str = report.attrib.get('UID')
                if not uid_str:
                    continue

                sender_el = report.find('E-From')
                if sender_el is not None:
                    sender_name = sender_el.attrib.get('realName', '')
                    sender_addr = sender_el.text or ''
                    sender = f'{sender_name} <{sender_addr}>' if sender_name else sender_addr
                else:
                    sender = 'Неизвестный отправитель'

                all_reports.append({
                    'uid': int(uid_str),
                    'flags': report.findtext('FLAGS', ''),
                    'from': sender,
                    'subject': report.findtext('Subject', '(без темы)'),
                    'date': _format_date(
                        (report.find('INTERNALDATE').attrib.get('localTime', '')
                         if report.find('INTERNALDATE') is not None else '')
                    ),
                })
        except Exception:
            logger.exception("Ошибка при парсинге батча from=%d", start)

    all_reports.sort(key=lambda x: x['uid'])
    return all_reports


def _fetch_body_and_attachments(
    session: requests.Session, url_id: str, uid: str
) -> tuple[str, list[tuple[str, bytes]]]:
    try:
        r = session.get(
            f'{BASE_URL}/Session/{url_id}/FORMAT/hPronto-/INBOX-MM-1/{uid}',
            verify=False,
            timeout=20,
        )
        html_content = r.text

        body_match = re.search(
            r'class="pronto-RFC822-body">(.*?)<div class="textEnd"',
            html_content, re.DOTALL
        )
        body_html = body_match.group(1) if body_match else html_content
        body_text = _strip_html(body_html)

        attachments = []
        for match in re.finditer(
            r'attachment-name="([^"]+)"[\s\S]*?attachment-ref="([^"]+)"', html_content
        ):
            attach_name = match.group(1)
            attach_url = match.group(2)
            try:
                file_resp = session.get(f'{BASE_URL}{attach_url}', verify=False, timeout=30)
                if file_resp.status_code == 200:
                    attachments.append((attach_name, file_resp.content))
            except Exception:
                logger.exception("Ошибка скачивания вложения %s", attach_name)

        return body_text, attachments

    except Exception:
        logger.exception("Ошибка при получении письма UID=%s", uid)
        return '(не удалось получить тело письма)', []


def fetch_new_messages(
    login: str,
    password: str,
    last_uid: int
) -> tuple[list[dict] | None, int]:
    """
    Логинится, проверяет почту, закрывает сессию.
    Возвращает (письма, новый_last_uid).
    None вместо писем — не удалось авторизоваться.
    """
    session = _make_session()
    try:
        login_result = _login(session, login, password)
    except Exception:
        logger.exception("Ошибка соединения при логине для %s", login)
        return None, last_uid
    if login_result is None:
        return AUTH_FAILED, last_uid
    url_id, _ = login_result
    try:
        all_reports = _fetch_all_reports(session, url_id)

        if all_reports is None:
            return None, last_uid

        if not all_reports:
            return [], last_uid

        max_uid = max(r['uid'] for r in all_reports)

        if last_uid == 0:
            candidates = [r for r in all_reports if 'Seen' not in r['flags']]
        else:
            candidates = [r for r in all_reports
                          if r['uid'] > last_uid and 'Seen' not in r['flags']]

        results = []
        for report in candidates:
            body, attachments = _fetch_body_and_attachments(session, url_id, str(report['uid']))
            results.append({
                'uid': str(report['uid']),
                'subject': report['subject'],
                'from': report['from'],
                'date': report['date'],
                'body': body,
                'attachments': attachments,
            })

        return results, max_uid

    except Exception:
        logger.exception("Ошибка при получении писем для %s", login)
        return [], last_uid

    finally:
        _logout(session, url_id)


def format_message(letter: dict) -> str:
    MAX_BODY = 3500

    def esc(text: str) -> str:
        for ch in r'\_*[]()~`>#+-=|{}.!':
            text = text.replace(ch, f'\\{ch}')
        return text

    body = letter['body']
    if len(body) > MAX_BODY:
        body = body[:MAX_BODY] + '\n\n…\\(письмо обрезано\\)'

    attach_line = ''
    if letter['attachments']:
        names = '\n'.join(esc(name) for name, _ in letter['attachments'])
        attach_line = f'\n📎 *Вложения:*\n{names}'

    return (
        f'📨 *Новое письмо*\n\n'
        f'*От:* {esc(letter["from"])}\n'
        f'*Тема:* {esc(letter["subject"])}\n'
        f'*Дата:* {esc(letter["date"])}\n'
        f'{"—" * 20}\n'
        f'{esc(body)}\n'
        f'{"—" * 20}'
        f'{attach_line}'
    )


def get_attachment_files(letter: dict) -> list[tuple[str, io.BytesIO]]:
    return [(name, io.BytesIO(data)) for name, data in letter['attachments']]