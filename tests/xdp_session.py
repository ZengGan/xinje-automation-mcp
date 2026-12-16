"""One stdio MCP session per test run. Keep CLI batch mode for cold-open comparisons."""
import json
import queue
import subprocess
import threading


class McpSession:
    def __init__(self, exe):
        self.exe = exe
        self.seq = 0
        self.replies = queue.Queue()

    def __enter__(self):
        self.process = subprocess.Popen(
            [str(self.exe), 'serve'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            encoding='utf-8', bufsize=1)
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.request('initialize', {'protocolVersion': '2024-11-05', 'capabilities': {},
                                        'clientInfo': {'name': 'xdp-tests', 'version': '1'}})
            self._send({'method': 'notifications/initialized'})
            self.tools = {t['name'] for t in self.request('tools/list', {})['tools']}
            return self
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            for line in self.process.stdout:
                self.replies.put(line)
        finally:
            self.replies.put(None)

    def _send(self, msg):
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', **msg}, ensure_ascii=False) + '\n')
        self.process.stdin.flush()

    def request(self, method, params, timeout=300):
        self.seq += 1
        self._send({'id': self.seq, 'method': method, 'params': params})
        try:
            line = self.replies.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError(f'MCP timeout on {method} #{self.seq}') from exc
        if line is None:
            raise RuntimeError(f'MCP server closed stdout during {method}')
        msg = json.loads(line)
        if msg.get('id') != self.seq or 'error' in msg:
            raise RuntimeError(f'Unexpected RPC response: {msg}')
        return msg['result']

    def batch(self, calls, timeout=300):
        rows = []
        for call in calls:
            name = call['tool']
            if name not in self.tools:
                raise ValueError(f'Unadvertised tool: {name}')
            response = self.request('tools/call', {'name': name, 'arguments': call['args']}, timeout)
            result = json.loads(response['content'][0]['text'])
            rows.append({'tool': name, 'ok': not response['isError'] and result['ok'], 'result': result})
        return {'ok': all(row['ok'] for row in rows), 'results': rows}

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()

    def __exit__(self, *args):
        self.close()
