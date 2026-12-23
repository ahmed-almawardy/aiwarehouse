# C types for accounting.py (pure-Python mode: the .py stays the single source).
import cython

# C-level str.find for the XML scans (the .py binds these names to str.find when it runs uncompiled).
cdef extern from *:
    """
    #define __pyx_accounting_find(text, needle, start, end) PyUnicode_Find(text, needle, start, end, 1)
    #define __pyx_accounting_find_char(text, character, start, end) PyUnicode_FindChar(text, character, start, end, 1)
    """
    Py_ssize_t _find "__pyx_accounting_find" (object text, object needle, Py_ssize_t start, Py_ssize_t end) except -2
    Py_ssize_t _find_char "__pyx_accounting_find_char" (object text, Py_UCS4 character, Py_ssize_t start, Py_ssize_t end) except -2

cdef object _MISSING, _EMPTY, _ONE, _ZERO, _LATEST, _EXCEL_EPOCH, _EXCEL_EPOCH_DAY, _UTC, _LOCAL_ZONE
cdef long _EXCEL_EPOCH_ORDINAL
cdef int _SALE, _RETURN, _TRANSFER, _OTHER

cpdef str clean(object text)

@cython.locals(index=Py_ssize_t, code=long)
cdef bint _digits(str value, Py_ssize_t start, Py_ssize_t end) except -1

@cython.locals(length=Py_ssize_t, start=Py_ssize_t, dot=Py_ssize_t)
cdef bint _plain_number(str value, bint allow_dot) except -1

@cython.locals(value=str)
cpdef object parse_decimal(object text)

@cython.locals(value=str)
cpdef object parse_integer(object text)

cdef object _fast_date(str value)

cpdef set_zone(object zone)

cdef object _local(object moment)

@cython.locals(minutes=int)
cdef object _zone_minutes(str text)

@cython.locals(parts=list, clock=list, day=str, year=str, hour=int, minute=int, second=int, position=Py_ssize_t)
cdef object _written_moment(str value)

cdef object _moment(str value)

cpdef object stored_date(int kind, object text)

@cython.locals(value=str)
cpdef object parse_date(object text)

@cython.locals(value=str, day=str, clock=str)
cpdef object parse_datetime(object text)

@cython.locals(value=str)
cpdef bint parse_boolean(object text) except -1

cpdef object parse_value(int kind, object text)

@cython.locals(value=str)
cpdef bint value_ok(int kind, object text) except -1

cpdef bint is_blank(object value) except -1

cpdef list compile_columns(object columns)

@cython.locals(problems=dict, kind=int, required=bint, nullable=bint)
cpdef dict row_problems(object spec, dict cells)

@cython.locals(results=list, invalid=Py_ssize_t, problems=dict)
cpdef tuple validate_rows(object spec, object cells_list)

@cython.locals(text=str)
cpdef object cell_text(object value)

cpdef str name_key(str name)

@cython.locals(character=Py_UCS4)
cdef bint _has_letter(str text) except -1

@cython.locals(limit=Py_ssize_t, index=Py_ssize_t, best=Py_ssize_t, most=Py_ssize_t, count=Py_ssize_t, widest=Py_ssize_t,
               filled=list, cells=list)
cpdef Py_ssize_t header_row(list rows, object names) except -1

@cython.locals(rows=list, row=list, width=Py_ssize_t, last=Py_ssize_t, size=Py_ssize_t, first=Py_ssize_t)
cpdef tuple shape_rows(object raw_rows, bint already_text=*, object names=*)

@cython.locals(result=list, cells=dict, known=dict)
cpdef list build_cells(object body, object present, object defaults, object dated=*)

@cython.locals(result=list, parts=list)
cpdef list json_objects(object items)

@cython.locals(data=bytearray, index=Py_ssize_t, text=str, ids=list, part=str)
cpdef list random_ids(Py_ssize_t count)

cdef str _xml_text(str raw)

@cython.locals(parts=list, pieces=list, position=Py_ssize_t, start=Py_ssize_t, end=Py_ssize_t, size=Py_ssize_t,
               content=Py_ssize_t, close=Py_ssize_t, after=Py_UCS4)
cdef str _runs_text(str fragment)

@cython.locals(position=Py_ssize_t, start=Py_ssize_t, size=Py_ssize_t, end=Py_ssize_t, following=Py_UCS4)
cdef bint _root_is(str text, str name) except -1

@cython.locals(strings=list, position=Py_ssize_t, start=Py_ssize_t, end=Py_ssize_t, size=Py_ssize_t, after=Py_UCS4)
cpdef list xlsx_shared_strings(str text)

cdef bint _space(Py_UCS4 character) noexcept

cdef bint _tag_follows(str text, Py_ssize_t position) except -1

@cython.locals(number=long, index=Py_ssize_t, code=long)
cdef long _number_at(str text, Py_ssize_t start, Py_ssize_t end) except? -1

@cython.locals(index=long, position=Py_ssize_t, code=long)
cdef long _column_at(str text, Py_ssize_t start, Py_ssize_t end) except? -1

@cython.locals(length=Py_ssize_t, start=Py_ssize_t)
cdef bint _canonical_integer(str raw) except -1

cpdef object excel_date(object value, bint as_timedelta)

cdef str _two(long number)

@cython.locals(ordinal=long, seconds=long)
cpdef str excel_date_text(object value)

@cython.locals(length=Py_ssize_t, start=Py_ssize_t, dot=Py_ssize_t, first=Py_ssize_t)
cdef bint _short_decimal(str raw) except -1

@cython.locals(open_tag=Py_ssize_t, close=Py_ssize_t, open_end=Py_ssize_t, raw=str, dated=bint)
cdef object _cell_text_at(str text, Py_ssize_t start, Py_ssize_t end, str kind, long style, list shared_text,
                          object date_styles, object timedelta_styles, object to_date, dict dates)

@cython.locals(rows=list, cells=list, shared_text=list, position=Py_ssize_t, data_start=Py_ssize_t, data_end=Py_ssize_t,
               row_start=Py_ssize_t, tag_end=Py_ssize_t, row_end=Py_ssize_t, column=Py_ssize_t, cursor=Py_ssize_t,
               cell_start=Py_ssize_t, cell_tag_end=Py_ssize_t, cell_end=Py_ssize_t, at=Py_ssize_t, name_start=Py_ssize_t,
               name_end=Py_ssize_t, value_end=Py_ssize_t, style=long, kind=str, name=Py_UCS4, dates=dict)
cpdef list xlsx_sheet_rows(str text, list shared, object date_styles, object timedelta_styles, object to_date, Py_ssize_t max_rows)

cpdef str xml_escape(str text)

cpdef str column_letter(object index)

cpdef object excel_serial(object value)

cdef str _number_text(object value)

cpdef str cell_xml(object reference, object value, long style)

@cython.locals(parts=list, letters=list, number=Py_ssize_t, cells=list, index=Py_ssize_t, style=long)
cpdef str rows_xml(object rows, Py_ssize_t first_row)

cdef bint _number_as_is(int kind, str text) except -1

@cython.locals(letters=list, parts=list, notes=list, number=Py_ssize_t, position=Py_ssize_t, row_cells=list,
               index=Py_ssize_t, cells=dict, kind=int, style=long, problem_style=long, date_style=long, datetime_style=long,
               date_serials=dict, datetime_serials=dict, serials=dict)
cpdef tuple sheet_rows_xml(object spec, object rows, list problems, Py_ssize_t first_row, tuple styles)

@cython.locals(texts=dict, comments=list, shapes=list, shape_id=Py_ssize_t, text=str)
cpdef tuple notes_xml(object notes, object labels, str author)

@cython.locals(text=str)
cpdef str norm(object value)

cdef object _amount(object key, dict cells)

cdef int _kind(object key, object label_key, dict cells) except -1

cdef object _when(object key, dict cells, dict dated)

@cython.locals(position=Py_ssize_t, seen=dict)
cdef object _match(dict cells, object rules, dict indexes, list matched)

cdef object _amounts(dict cells, int kind, tuple settings, list parts)

@cython.locals(sales=list, excluded=list, counts=dict, months=dict, fee_sums=list, unlinked=dict, charges=dict, transfers=list,
               matched=list, dated=dict, parts=list, amount_settings=tuple, number=Py_ssize_t, index=Py_ssize_t, kind=int,
               has_date=bint, inside=bint, cells=dict)
cpdef dict collect_sales(object rows, object spec, object rules, dict indexes, dict product_of, tuple settings, object period, Py_ssize_t max_listed)

cdef object _oldest(object props, object lots)

cdef object _typed_price(object props, dict typed, object when)

@cython.locals(last_price=dict)
cpdef cost_sales(object sales, object lines, object lots, dict typed, object fallback_price)
