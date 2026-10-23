"""
Implements rencode - a modified version of bencode - as outlined in https://github.com/aresch/rencode/blob/master/SPEC.md

In essence, a single byte type code identifies data type, with common values reserved for efficiency (eg. 0x3F is a 16b signed int, and 0x2B is 43)
"""
