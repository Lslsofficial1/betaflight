#!/usr/bin/env python3
"""Read-only LSP probe for clangd's conditional-code highlighting.

Use --expect-inactive-regions to verify a modern server. No VS Code restart,
firmware compilation, source editing or flashing is performed.
"""

import argparse
import json
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time


def read_messages(stream, messages):
    try:
        while True:
            headers = {}
            while True:
                line = stream.readline()
                if not line:
                    raise EOFError('clangd closed its LSP output')
                if line == b'\r\n':
                    break
                name, value = line.decode('ascii').split(':', 1)
                headers[name.lower()] = value.strip()
            remaining = int(headers['content-length'])
            chunks = []
            while remaining:
                chunk = stream.read(remaining)
                if not chunk:
                    raise EOFError('incomplete LSP message')
                chunks.append(chunk)
                remaining -= len(chunk)
            messages.put(json.loads(b''.join(chunks)))
    except Exception as error:
        messages.put(error)


def probe(binary, project, expect_modern):
    settings = json.loads((project / '.vscode/settings.json').read_text(encoding='utf-8'))
    arguments = [a for a in settings['clangd.arguments'] if a != '--background-index']
    source = project / 'src/main/drivers/accgyro/accgyro_mpu.c'
    header = project / 'src/main/target/common_pre.h'
    lines = header.read_text(encoding='utf-8').splitlines()
    inactive_start = lines.index('#if !defined(USE_CONFIG)')
    inactive_end = lines.index('#endif // !defined(USE_CONFIG)')
    messages = queue.Queue()
    regions = {}
    diagnostics = {}
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen([binary, '--background-index=false', '--log=error'] + arguments,
                                   cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        threading.Thread(target=read_messages, args=(process.stdout, messages), daemon=True).start()

        def send(method, params, request_id=None):
            message = {'jsonrpc': '2.0', 'method': method, 'params': params}
            if request_id is not None:
                message['id'] = request_id
            body = json.dumps(message).encode('utf-8')
            process.stdin.write(('Content-Length: %d\r\n\r\n' % len(body)).encode('ascii') + body)
            process.stdin.flush()

        def receive_until(predicate):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                message = messages.get(timeout=max(0.01, deadline - time.monotonic()))
                if isinstance(message, Exception):
                    raise message
                method = message.get('method')
                if method == 'textDocument/inactiveRegions':
                    params = message['params']
                    regions[params['textDocument']['uri']] = params['regions']
                elif method == 'textDocument/publishDiagnostics':
                    diagnostics[message['params']['uri']] = message['params']['diagnostics']
                if method and 'id' in message:
                    reply = json.dumps({'jsonrpc': '2.0', 'id': message['id'], 'result': None}).encode('utf-8')
                    process.stdin.write(('Content-Length: %d\r\n\r\n' % len(reply)).encode('ascii') + reply)
                    process.stdin.flush()
                if predicate(message):
                    if 'error' in message:
                        raise RuntimeError(message['error'])
                    return message
            raise TimeoutError('clangd LSP response timed out')

        def open_file(path):
            send('textDocument/didOpen', {'textDocument': {
                'uri': path.as_uri(), 'languageId': 'c', 'version': 1,
                'text': path.read_text(encoding='utf-8')}})

        try:
            send('initialize', {'processId': None, 'rootUri': project.as_uri(), 'capabilities': {
                'textDocument': {'inactiveRegionsCapabilities': {'inactiveRegions': True},
                                 'semanticTokens': {'requests': {'full': True},
                                                    'tokenTypes': [], 'tokenModifiers': []}}}}, 1)
            initialized = receive_until(lambda m: m.get('id') == 1)['result']
            capabilities = initialized['capabilities']
            send('initialized', {})

            # Prime clangd's header-includer cache with the real board's C unit.
            open_file(source)
            send('textDocument/semanticTokens/full', {'textDocument': {'uri': source.as_uri()}}, 2)
            receive_until(lambda m: m.get('id') == 2)
            open_file(header)
            send('textDocument/semanticTokens/full', {'textDocument': {'uri': header.as_uri()}}, 3)
            tokens = receive_until(lambda m: m.get('id') == 3)['result']['data']
            modern = bool(capabilities.get('inactiveRegionsProvider'))
            if modern and header.as_uri() not in regions:
                receive_until(lambda m: header.as_uri() in regions)

            token_types = capabilities['semanticTokensProvider']['legend']['tokenTypes']
            line = 0
            comments = 0
            for index in range(0, len(tokens), 5):
                line += tokens[index]
                if inactive_start <= line <= inactive_end and token_types[tokens[index + 3]] == 'comment':
                    comments += 1
            matching = [r for r in regions.get(header.as_uri(), [])
                        if r['start']['line'] <= inactive_start + 2 < r['end']['line']]
            errors = [d for d in diagnostics.get(source.as_uri(), []) if d.get('severity') == 1]
            result = {'server': initialized.get('serverInfo'), 'inactive_regions_provider': modern,
                      'screenshot_branch_region': matching,
                      'comment_tokens_in_screenshot_branch': comments,
                      'translation_unit_errors': len(errors)}
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if expect_modern and (not modern or not matching or comments or errors):
                raise RuntimeError('modern inactive-region highlighting or ARM parsing check failed')
            send('shutdown', None, 4)
            receive_until(lambda m: m.get('id') == 4)
            send('exit', None)
            process.wait(timeout=5)
            return result
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            process.stdin.close()
            process.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-path', default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--clangd', required=True, help='Actual clangd binary to probe')
    parser.add_argument('--expect-inactive-regions', action='store_true')
    args = parser.parse_args()
    probe(args.clangd, Path(args.project_path).resolve(), args.expect_inactive_regions)


if __name__ == '__main__':
    main()
