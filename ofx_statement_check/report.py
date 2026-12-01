from typing import List, Tuple
from .check import Finding, key_scope
from .ofx import Document


def render(paths: List[str], docs: List[Document], findings: List[Finding]) -> Tuple[str, int]:
    lines = []  # type: List[str]
    for finding in findings:
        prefix = 'compare' if finding.file_index == 2 else paths[finding.file_index].encode('unicode_escape').decode('ascii')
        lines.append('%s: %s: %s\n' % (prefix, finding.kind, finding.detail))
    accounts = {key_scope(statement.key, index) for index, doc in enumerate(docs) for statement in doc.statements if statement.key is not None}
    records = sum(len(doc.records) for doc in docs)
    lines.append('summary: %d findings (%d files, %d accounts, %d records)\n' % (len(findings), len(docs), len(accounts), records))
    return ''.join(lines), int(bool(findings))
