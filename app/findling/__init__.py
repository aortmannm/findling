"""Deprecated: Findling is now called Seekloft.

Connectors written before the rename import ``findling.sdk`` and friends. They get the
same ``seekloft`` modules, with a deprecation warning. This package goes away after a
deprecation period; change such imports to ``seekloft``.
"""

import warnings

from seekloft.legacy import alias_package

warnings.warn(
    "The 'findling' package is now called 'seekloft'; change 'import findling…' to "
    "'import seekloft…'. The old name will go.",
    DeprecationWarning,
    stacklevel=2,
)
alias_package(__name__)
