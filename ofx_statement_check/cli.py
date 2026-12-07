import sys
from typing import List, TextIO
from .check import check_documents
from .load import InputError, read_text
from .ofx import Document, parse_ofx
from .report import render


def main(argv: List[str], stdout: TextIO, stderr: TextIO) -> int:
    if len(argv) not in (1, 2):
        stderr.write('error: expected one or two FILE paths\n')
        return 2
    if any(path.startswith('-') for path in argv):
        stderr.write('error: unknown option\n')
        return 2
    docs = []  # type: List[Document]
    for index, path in enumerate(argv, 1):
        try:
            docs.append(parse_ofx(read_text(path)))
        except InputError as error:
            stderr.write('error: file %d %s\n' % (index, error))
            return 2
    output, code = render(argv, docs, check_documents(docs))
    stdout.write(output)
    return code


def main_cli() -> int:
    """Console-script entry point."""
    return main(sys.argv[1:], sys.stdout, sys.stderr)
