# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License.
"""Implementation of tool support over LSP."""
from __future__ import annotations

import copy
import json
import os
import pathlib
import re
import sys
import traceback
from typing import Any, Optional, Sequence


# **********************************************************
# Update sys.path before importing any bundled libraries.
# **********************************************************
def update_sys_path(path_to_add: str, strategy: str) -> None:
    """Add given path to `sys.path`."""
    if path_to_add not in sys.path and os.path.isdir(path_to_add):
        if strategy == "useBundled":
            sys.path.insert(0, path_to_add)
        elif strategy == "fromEnvironment":
            sys.path.append(path_to_add)


# Ensure that we can import LSP libraries, and other bundled libraries.
update_sys_path(
    os.fspath(pathlib.Path(__file__).parent.parent / "libs"),
    os.getenv("LS_IMPORT_STRATEGY", "useBundled"),
)

# **********************************************************
# Imports needed for the language server goes below this.
# **********************************************************

import lsp_jsonrpc as jsonrpc
import lsp_utils as utils
import lsprotocol.types as lsp
from pygls import uris, workspace
from pygls.lsp.server import LanguageServer

WORKSPACE_SETTINGS = {}
GLOBAL_SETTINGS = {}
RUNNER = pathlib.Path(__file__).parent / "lsp_runner.py"

MAX_WORKERS = 5
LSP_SERVER = LanguageServer(
    name="Python Style Checker", version="v0.1.0", max_workers=MAX_WORKERS
)


# **********************************************************
# Tool specific code begins
# **********************************************************


TOOL_MODULE = "python-style-checker"
TOOL_DISPLAY = "Python Style Checker"



# === Imports ===

import autopep8
import isort
import subprocess
import re
import difflib



# === Config & Constants ===

PYDOCFORMATTER_ARGS = [
    '--tab-width', '4',
    '--close-quotes-on-newline',
    '--pre-summary-newline',
    '--no-final-period'
]

PYDOCFORMATTER_ARGS = [
    '--style', 'numpydoc',
    '--no-final-period',
    '--write',
]

AUTOPEP8_ARGS = {
    'aggressive': 3,
    'experimental': True,
    'ignore': ['E401', 'E402', 'E303']
}

ISORT_ARGS = isort.Config(
    balanced_wrapping=True,
    float_to_top=False,
    line_length=79,
    include_trailing_comma=True,
    use_parentheses=True,
    ensure_newline_before_comments=True,
)

GEN_HEADER_REGEX = re.compile(
    r'(?:# *===(.*)===)',
)


# === Helpers ===

def get_text_doc(
    uri: str
) -> workspace.TextDocument:
    """
    Simplifies getting a text document

    Parameters
    ----------
    uri : str
        The document URI

    Returns
    -------
    workspace.TextDocument
        The requested text document
    """
    return LSP_SERVER.workspace.get_text_document(uri)


def pub_diagnostics(
    uri: str,
    diagnostics: list[lsp.Diagnostic]
) -> None:
    """
    Simplifies publishing text document diagnostics

    Parameters
    ----------
    uri : str
        The document URI
    diagnostics : list[lsp.Diagnostic]
        The diagnostics to publish
    """
    LSP_SERVER.text_document_publish_diagnostics(
        lsp.PublishDiagnosticsParams(uri, diagnostics)
    )

def gen_diagnostic(
    start: lsp.Position,
    end: lsp.Position,
    message: str,
    severity: lsp.DiagnosticSeverity
) -> lsp.Diagnostic:
    """
    Simplifies generating a diagnostic

    Parameters
    ----------
    start : lsp.Position
        The diagnostic's start position
    end : lsp.Position
        The diagnostic's end position
    message : str
        The diagnostic's message
    severity : lsp.DiagnosticSeverity
        The diagnostic's severity

    Returns
    -------
    lsp.Diagnostic
        The generated diagnostic
    """
    return lsp.Diagnostic(
        range=lsp.Range(start, end),
        message=message,
        severity=severity,
        source=TOOL_MODULE
    )


def log_msg(
    message: str,
    msg_type: lsp.MessageType
) -> None:
    """
    Logs a message to the extension's output window

    Parameters
    ----------
    message : str
        The message to log
    msg_type : lsp.MessageType
        The message type
    """
    LSP_SERVER.window_log_message(
        lsp.LogMessageParams(msg_type, message)
    )


# **********************************************************
# Linting features start here
# **********************************************************



# === Actions ===

@LSP_SERVER.feature(lsp.TEXT_DOCUMENT_DID_OPEN)
def did_open(params: lsp.DidOpenTextDocumentParams) -> None:
    """LSP handler for textDocument/didOpen request."""
    document = get_text_doc(params.text_document.uri)
    diagnostics = _check_style_diagnostics(document)
    pub_diagnostics(document.uri, diagnostics)


@LSP_SERVER.feature(lsp.TEXT_DOCUMENT_DID_SAVE)
def did_save(params: lsp.DidSaveTextDocumentParams) -> None:
    """LSP handler for textDocument/didSave request."""
    document = get_text_doc(params.text_document.uri)
    diagnostics = _check_style_diagnostics(document)
    pub_diagnostics(document.uri, diagnostics)


@LSP_SERVER.feature(lsp.TEXT_DOCUMENT_DID_CHANGE)
def did_change(params: lsp.DidChangeTextDocumentParams) -> None:
    """LSP handler for textDocument/didChange request."""
    document = get_text_doc(params.text_document.uri)
    diagnostics = _check_style_diagnostics(document)
    pub_diagnostics(document.uri, diagnostics)


@LSP_SERVER.feature(lsp.TEXT_DOCUMENT_DID_CLOSE)
def did_close(params: lsp.DidCloseTextDocumentParams) -> None:
    """LSP handler for textDocument/didClose request."""
    document = get_text_doc(params.text_document.uri)
    pub_diagnostics(document.uri, [])


def _check_style_diagnostics(document: workspace.TextDocument) -> list[lsp.Diagnostic]:
    """Generate diagnostics for style issues."""
    original = document.source
    formatted = autopep8.fix_code(original, AUTOPEP8_ARGS)

    diagnostics = []
    original_lines = original.splitlines()
    formatted_lines = formatted.splitlines()

    # Use Differ for line-level changes
    differ = difflib.Differ()
    diff = list(differ.compare(original_lines, formatted_lines))

    original_line_num = 0
    formatted_line_num = 0

    for line in diff:
        if line.startswith('  '):  # Unchanged line - check character differences
            orig = original_lines[original_line_num] if original_line_num < len(original_lines) else ''
            fmt = formatted_lines[formatted_line_num] if formatted_line_num < len(formatted_lines) else ''

            if orig != fmt:
                matcher = difflib.SequenceMatcher(None, orig, fmt)
                for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                    if tag in ('delete', 'replace', 'insert'):
                        diagnostics.append(gen_diagnostic(
                            start=lsp.Position(line=original_line_num, character=i1),
                            end=lsp.Position(line=original_line_num, character=max(i2, i1 + 1)),
                            message=f"Style: expected '{fmt[j1:j2]}'" if tag == 'insert' else f"Style: remove '{orig[i1:i2]}'",
                            severity=lsp.DiagnosticSeverity.Warning
                        ))

            original_line_num += 1
            formatted_line_num += 1

        elif line.startswith('- '):  # Line should be removed
            diagnostics.append(gen_diagnostic(
                start=lsp.Position(line=original_line_num, character=0),
                end=lsp.Position(line=original_line_num, character=len(line[2:])),
                message="Style: remove this line",
                severity=lsp.DiagnosticSeverity.Information
            ))
            original_line_num += 1

        elif line.startswith('+ '):  # Line should be added
            # Show diagnostic on the line before where it should be inserted
            insert_line = max(0, original_line_num - 1)
            diagnostics.append(gen_diagnostic(
                start=lsp.Position(line=insert_line, character=0),
                end=lsp.Position(line=insert_line, character=1),
                message=f"Style: add blank line after this" if line[2:].strip() == '' else f"Style: add line: {line[2:][:50]}",
                severity=lsp.DiagnosticSeverity.Hint
            ))
            formatted_line_num += 1

    return diagnostics

def run_pydocformatter(document: str) -> str:
    """
    Passes `document` through pydocstringformatter using subprocess,
    because that's easier than using the lib for some reason smh

    Parameters
    ----------
    document : str
        The document to format

    Returns
    -------
    str
        The formatted document
    """

    df_result = subprocess.run(
        ['pydocstringformatter', *PYDOCFORMATTER_ARGS, document],
        capture_output=True, text=True
    )

    if df_result.returncode not in (0, 32):
        print(f'Docformatter failed with return code {df_result.returncode}')
        print(f'Stdout: {df_result.stdout}')
        print(f'Stderr: {df_result.stderr}')
        print(f'Command: {["pydocstringformatter", *PYDOCFORMATTER_ARGS]}')


    return open(document, 'r').read()


def check_header_comments(document: str) -> str:
    """
    Checks for header comments and ensures proper spacing
    """
    lines = document.splitlines()
    modified: list[str] = []

    # process document
    for line in lines:
        if line.startswith('#') and (m := GEN_HEADER_REGEX.fullmatch(line)):
            # ensure 3 blank lines before header,
            # as long as we're not at the beginning
            to_add = 0
            if len(modified) > 3:
                for i in range(1,4):
                    if modified[-i].strip() != '':
                        to_add += 1

                modified.extend(
                    [''] * to_add
                )

            modified.append(f'# === {m[1].strip()} ===')
        else:
            modified.append(line)

    # ensure file ends with a newline (removed somewhere)
    if lines[-1] != '':
        return '\n'.join(modified) + '\n'
    return '\n'.join(modified)


def _check_style(document: str) -> list[dict[str, Any]]:
    """
    Enforces pep8 & 257 on a python document
    """

    modified = ''


    # === Process file ===

    modified = autopep8.fix_code(document, AUTOPEP8_ARGS)
    with open('_autopep8.py', 'w') as f: f.write(modified)
    with open('_docformatter.py', 'w') as f: f.write(modified)

    modified = run_pydocformatter('_docformatter.py')

    modified = isort.code(modified, config=ISORT_ARGS)
    with open('_isort.py', 'w') as f: f.write(modified)

    modified = check_header_comments(modified)
    with open('_headered.py', 'w') as f: f.write(modified)


    # === Generate diagnostics ===

    text, modified = document.splitlines(), modified.splitlines()
    diff = list(difflib.Differ().compare(text, modified))
    linen = 1
    diagnostics = []

    for i, line in enumerate(diff):
        # allow line ignore
        if line.endswith('PSC: ignore'):
            continue

        # append
        if line.startswith('+ '):
            diagnostics.append({
                'start': [i, 0],
                'end': [i, len(line[2:])],
                'text': line[2:].rstrip(),
                'type': 'append'
            })
            linen += 1

        # remove
        elif line.startswith('- '):
            diagnostics.append({
                'start': [i, 0],
                'end': [i, len(line)],
                'text': line[2:].rstrip(),
                'type': 'remove'
            })
            linen += 1

        elif line.startswith('  '):
            linen += 1

    return diagnostics


# **********************************************************
# Linting features end here
# **********************************************************



# **********************************************************
# Required Language Server Initialization and Exit handlers.
# **********************************************************
@LSP_SERVER.feature(lsp.INITIALIZE)
def initialize(params: lsp.InitializeParams) -> None:
    """LSP handler for initialize request."""
    log_to_output(f"CWD Server: {os.getcwd()}")

    paths = "\r\n   ".join(sys.path)
    log_to_output(f"sys.path used to run Server:\r\n   {paths}")

    if params.initialization_options:
        GLOBAL_SETTINGS.update(**params.initialization_options.get("globalSettings", {}))

        settings = params.initialization_options["settings"]
        _update_workspace_settings(settings)
        log_to_output(
            f"Settings used to run Server:\r\n{json.dumps(settings, indent=4, ensure_ascii=False)}\r\n"
        )
        log_to_output(
            f"Global settings:\r\n{json.dumps(GLOBAL_SETTINGS, indent=4, ensure_ascii=False)}\r\n"
        )


@LSP_SERVER.feature(lsp.EXIT)
def on_exit(_params: Optional[Any] = None) -> None:
    """Handle clean up on exit."""
    jsonrpc.shutdown_json_rpc()


@LSP_SERVER.feature(lsp.SHUTDOWN)
def on_shutdown(_params: Optional[Any] = None) -> None:
    """Handle clean up on shutdown."""
    jsonrpc.shutdown_json_rpc()


def _get_global_defaults():
    return {
        "path": GLOBAL_SETTINGS.get("path", []),
        "interpreter": GLOBAL_SETTINGS.get("interpreter", [sys.executable]),
        "args": GLOBAL_SETTINGS.get("args", []),
        "importStrategy": GLOBAL_SETTINGS.get("importStrategy", "useBundled"),
        "showNotifications": GLOBAL_SETTINGS.get("showNotifications", "off"),
    }


def _update_workspace_settings(settings):
    if not settings:
        key = os.getcwd()
        WORKSPACE_SETTINGS[key] = {
            "cwd": key,
            "workspaceFS": key,
            "workspace": uris.from_fs_path(key),
            **_get_global_defaults(),
        }
        return

    for setting in settings:
        key = uris.to_fs_path(setting["workspace"])
        WORKSPACE_SETTINGS[key] = {
            "cwd": key,
            **setting,
            "workspaceFS": key,
        }


# *****************************************************
# Logging and notification.
# *****************************************************
def log_to_output(
    message: str, msg_type: lsp.MessageType = lsp.MessageType.Log
) -> None:
    log_msg(message, msg_type)


def log_error(message: str) -> None:
    log_msg(message, lsp.MessageType.Error)
    if os.getenv("LS_SHOW_NOTIFICATION", "off") in ["onError", "onWarning", "always"]:
        LSP_SERVER.window_show_message(
            lsp.ShowMessageParams(lsp.MessageType.Error, message)
        )


def log_warning(message: str) -> None:
    log_msg(message, lsp.MessageType.Warning)
    if os.getenv("LS_SHOW_NOTIFICATION", "off") in ["onWarning", "always"]:
        LSP_SERVER.window_show_message(
            lsp.ShowMessageParams(lsp.MessageType.Warning, message)
        )


def log_always(message: str) -> None:
    log_msg(message, lsp.MessageType.Info)
    if os.getenv("LS_SHOW_NOTIFICATION", "off") in ["always"]:
        LSP_SERVER.window_show_message(
            lsp.ShowMessageParams(lsp.MessageType.Info, message)
        )


# *****************************************************
# Start the server.
# *****************************************************
if __name__ == "__main__":
    LSP_SERVER.start_io()
