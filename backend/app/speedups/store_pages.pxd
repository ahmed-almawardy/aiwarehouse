# C types for store_pages.py (pure-Python mode: the .py stays the single source).
import cython

@cython.locals(length=Py_ssize_t, end=Py_ssize_t, depth=Py_ssize_t, index=Py_ssize_t, quote=bint, escaped=bint,
               char=Py_UCS4, opener=Py_UCS4)
cpdef Py_ssize_t json_end(str text, Py_ssize_t start, Py_ssize_t limit)

@cython.locals(seen=set, found=list)
cpdef list unique_values(object values, Py_ssize_t limit)

@cython.locals(total=Py_ssize_t, length=Py_ssize_t, index=Py_ssize_t)
cpdef Py_ssize_t picture_distance(bytes first, bytes second)
