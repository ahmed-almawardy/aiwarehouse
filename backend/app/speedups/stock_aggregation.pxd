# C types for stock_aggregation.py (pure-Python mode: the .py stays the single source).
import cython

cdef tuple _EVENT_KEYS
cdef str _NO_MERCHANT

cdef object _text(object value, dict id_text)

cdef dict _timeline_bucket(object period, dict timeline)

@cython.locals(merchant_group=dict, product_group=dict, pair_group=dict, batches=dict, batch=dict)
cdef tuple _groups(object row, object merchant_name, dict merchants, dict products, dict product_merchants, dict id_text)

@cython.locals(bucket=dict, groups=tuple, group=dict, event_key=str)
cdef int _count(object row, int kind, long long quantity, object merchant_name, dict timeline, dict periods,
                dict combos, dict merchants, dict products, dict product_merchants, dict id_text) except -1

@cython.locals(timeline=dict, merchants=dict, products=dict, product_merchants=dict, id_text=dict,
               periods=dict, combos=dict, quantity="long long", delta="long long", kind=int)
cpdef tuple accumulate_stock_events(object initial_rows, object movement_rows, object received_types, object sold_types)
