"""
Central definition of servo control ranges and defaults.

Extracted from `robot_control_simple.py` to avoid GUI imports pulling in OpenCV.
"""
# 认为限定了一些范围
# control_list = {
#     1: {'description': '鼻子', 'min': 1500, 'max': 2100, 'init': 1500},
#     2: {'description': '左眉梢', 'min': 1500, 'max': 2000, 'init': 1500},
#     3: {'description': '左眉根上舵机(上下)', 'min': 1500, 'max': 2000, 'init': 1500},
#     4: {'description': '左眉根下舵机(左右)', 'min': 1000, 'max': 1500, 'init': 1500},
#     5: {'description': '右眉梢', 'min': 1000, 'max': 1500, 'init': 1500},
#     6: {'description': '右眉根上舵机', 'min': 1000, 'max': 1500, 'init': 1500},
#     7: {'description': '右眉根下舵机', 'min': 1500, 'max': 2000, 'init': 1500},
#     8: {'description': '左下眼皮', 'min': 1500, 'max': 1600, 'init': 1600},
#     9: {'description': '右下眼皮', 'min': 1400, 'max': 1500, 'init': 1400},
#     10: {'description': '左上眼皮', 'min': 1200, 'max': 1900, 'init': 1500},
#     11: {'description': '右上眼皮', 'min': 1300, 'max': 1800, 'init': 1500},
#     12: {'description': '中上唇左舵机(上下)', 'min': 1300, 'max': 1600, 'init': 1500},
#     13: {'description': '中上唇右舵机(前后)', 'min': 1300, 'max': 1500, 'init': 1500},
#     14: {'description': '左上唇舵机', 'min': 1500, 'max': 2000, 'init': 1500},
#     15: {'description': '右上唇舵机', 'min': 1100, 'max': 1500, 'init': 1500},
#     16: {'description': '中下唇左舵机(前后)', 'min': 1300, 'max': 1500, 'init': 1400},
#     17: {'description': '中下唇右舵机(上下)', 'min': 1300, 'max': 1700, 'init': 1500},
#     18: {'description': '左下唇舵机', 'min': 1100, 'max': 1600, 'init': 1500},
#     19: {'description': '右下唇舵机', 'min': 1400, 'max': 1900, 'init': 1500},
#     20: {'description': '左脸上下移动', 'min': 800, 'max': 1500, 'init': 1500},
#     21: {'description': '右脸上下移动', 'min': 1500, 'max': 2200, 'init': 1500},
#     22: {'description': '左嘴角上舵机上下', 'min': 1300, 'max': 1700, 'init': 1500},
#     23: {'description': '左嘴角下舵机前后', 'min': 1400, 'max': 1800, 'init': 1500},
#     24: {'description': '右嘴角上舵机上下', 'min': 1300, 'max': 1700, 'init': 1500},
#     25: {'description': '右嘴角下舵机前后', 'min': 1200, 'max': 2000, 'init': 1500},
#     26: {'description': '舌头前后移动', 'min': 900, 'max': 1500, 'init': 1500},
#     27: {'description': '舌头弯曲', 'min': 1500, 'max': 2000, 'init': 1600},
#     28: {'description': '左眼珠上下移动', 'min': 1100, 'max': 1900, 'init': 1500},
#     29: {'description': '右眼珠上下移动', 'min': 1100, 'max': 1900, 'init': 1400},
#     30: {'description': '左眼珠左右移动', 'min': 1000, 'max': 2000, 'init': 1580},
#     31: {'description': '右眼珠左右移动', 'min': 1000, 'max': 2000, 'init': 1580},
#     32: {'description': '下颌左右移动', 'min': 280, 'max': 320, 'init': 300},
#     33: {'description': '下颌前后移动', 'min': 330, 'max': 380, 'init': 380},
#     34: {'description': '下颌开合移动', 'min': 260, 'max': 450, 'init': 330},
#     35: {'description': '空位0', 'min': 0, 'max': 1600, 'init': 0},
#     36: {'description': '空位0', 'min': 0, 'max': 1500, 'init': 0},
#     37: {'description': '空位1', 'min': 0, 'max': 430, 'init': 0},
# }

# # 最原始给定的范围
# control_list = {
#     1: {'description': '鼻子', 'min': 1500, 'max': 2100, 'init': 1500},
#     2: {'description': '左眉梢', 'min': 1500, 'max': 2000, 'init': 1500},
#     3: {'description': '左眉根上舵机(上下)', 'min': 1500, 'max': 2000, 'init': 1500},
#     4: {'description': '左眉根下舵机(左右)', 'min': 1000, 'max': 1500, 'init': 1500},
#     5: {'description': '右眉梢', 'min': 1000, 'max': 1500, 'init': 1500},
#     6: {'description': '右眉根上舵机', 'min': 1000, 'max': 1500, 'init': 1500},
#     7: {'description': '右眉根下舵机', 'min': 1500, 'max': 2000, 'init': 1500},
#     8: {'description': '左下眼皮', 'min': 1500, 'max': 1600, 'init': 1600},
#     9: {'description': '右下眼皮', 'min': 1400, 'max': 1500, 'init': 1400},
#     10: {'description': '左上眼皮', 'min': 1200, 'max': 1900, 'init': 1500},
#     11: {'description': '右上眼皮', 'min': 1300, 'max': 1800, 'init': 1500},
#     12: {'description': '中上唇左舵机(上下)', 'min': 1200, 'max': 1600, 'init': 1500},
#     13: {'description': '中上唇右舵机(前后)', 'min': 1300, 'max': 1700, 'init': 1500},
#     14: {'description': '左上唇舵机', 'min': 1500, 'max': 2200, 'init': 1500},
#     15: {'description': '右上唇舵机', 'min': 800, 'max': 1500, 'init': 1500},
#     16: {'description': '中下唇左舵机(前后)', 'min': 1000, 'max': 1500, 'init': 1400},
#     17: {'description': '中下唇右舵机(上下)', 'min': 1300, 'max': 1700, 'init': 1500},
#     18: {'description': '左下唇舵机', 'min': 1100, 'max': 1600, 'init': 1500},
#     19: {'description': '右下唇舵机', 'min': 1400, 'max': 1900, 'init': 1500},
#     20: {'description': '左脸上下移动', 'min': 800, 'max': 1500, 'init': 1500},
#     21: {'description': '右脸上下移动', 'min': 1500, 'max': 2200, 'init': 1500},
#     22: {'description': '左嘴角上舵机上下', 'min': 1100, 'max': 1700, 'init': 1500},
#     23: {'description': '左嘴角下舵机前后', 'min': 1000, 'max': 1800, 'init': 1500},
#     24: {'description': '右嘴角上舵机上下', 'min': 1300, 'max': 1900, 'init': 1500},
#     25: {'description': '右嘴角下舵机前后', 'min': 1200, 'max': 2000, 'init': 1500},
#     26: {'description': '舌头前后移动', 'min': 900, 'max': 1500, 'init': 1500},
#     27: {'description': '舌头弯曲', 'min': 1500, 'max': 2000, 'init': 1600},
#     28: {'description': '左眼珠上下移动', 'min': 1100, 'max': 1900, 'init': 1500},
#     29: {'description': '右眼珠上下移动', 'min': 1100, 'max': 1900, 'init': 1400},
#     30: {'description': '左眼珠左右移动', 'min': 1000, 'max': 2000, 'init': 1580},
#     31: {'description': '右眼珠左右移动', 'min': 1000, 'max': 2000, 'init': 1580},
#     32: {'description': '下颌左右移动', 'min': 280, 'max': 320, 'init': 300},
#     33: {'description': '下颌前后移动', 'min': 330, 'max': 380, 'init': 380},
#     34: {'description': '下颌开合移动', 'min': 260, 'max': 450, 'init': 330},
#     35: {'description': '空位0', 'min': 0, 'max': 1600, 'init': 0},
#     36: {'description': '空位0', 'min': 0, 'max': 1500, 'init': 0},
#     37: {'description': '空位1', 'min': 0, 'max': 430, 'init': 0},
# }

# # 新限定范围
# control_list = {
#     1: {'description': '鼻子', 'min': 1500, 'max': 2100, 'init': 1500},
#     2: {'description': '左眉梢', 'min': 1500, 'max': 2000, 'init': 1500},
#     3: {'description': '左眉根上舵机(上下)', 'min': 1500, 'max': 2000, 'init': 1500},
#     4: {'description': '左眉根下舵机(左右)', 'min': 1000, 'max': 1500, 'init': 1500},
#     5: {'description': '右眉梢', 'min': 1000, 'max': 1500, 'init': 1500},
#     6: {'description': '右眉根上舵机', 'min': 1000, 'max': 1500, 'init': 1500},
#     7: {'description': '右眉根下舵机', 'min': 1500, 'max': 2000, 'init': 1500},
#     8: {'description': '左下眼皮', 'min': 1500, 'max': 1600, 'init': 1600},
#     9: {'description': '右下眼皮', 'min': 1400, 'max': 1500, 'init': 1400},
#     10: {'description': '左上眼皮', 'min': 1200, 'max': 1900, 'init': 1500},
#     11: {'description': '右上眼皮', 'min': 1300, 'max': 1800, 'init': 1500},
#     12: {'description': '中上唇左舵机(上下)', 'min': 1200, 'max': 1441, 'init': 1440},
#     13: {'description': '中上唇右舵机(前后)', 'min': 1300, 'max': 1700, 'init': 1700},
#     14: {'description': '左上唇舵机', 'min': 1800, 'max': 1921, 'init': 1800},
#     15: {'description': '右上唇舵机', 'min': 1080, 'max': 1200, 'init': 1200},
#     16: {'description': '中下唇左舵机(前后)', 'min': 1300, 'max': 1400, 'init': 1400},
#     17: {'description': '中下唇右舵机(上下)', 'min': 1300, 'max': 1700, 'init': 1500},
#     18: {'description': '左下唇舵机', 'min': 1100, 'max': 1600, 'init': 1500},
#     19: {'description': '右下唇舵机', 'min': 1400, 'max': 1900, 'init': 1500},
#     20: {'description': '左脸上下移动', 'min': 800, 'max': 1500, 'init': 1500},
#     21: {'description': '右脸上下移动', 'min': 1500, 'max': 2200, 'init': 1500},
#     22: {'description': '左嘴角上舵机上下', 'min': 1100, 'max': 1520, 'init': 1100},
#     23: {'description': '左嘴角下舵机前后', 'min': 1560, 'max': 1800, 'init': 1800},
#     24: {'description': '右嘴角上舵机上下', 'min': 1480, 'max': 1900, 'init': 1900},
#     25: {'description': '右嘴角下舵机前后', 'min': 1200, 'max': 1440, 'init': 1200},
#     26: {'description': '舌头前后移动', 'min': 900, 'max': 1500, 'init': 1500},
#     27: {'description': '舌头弯曲', 'min': 1500, 'max': 2000, 'init': 1600},
#     28: {'description': '左眼珠上下移动', 'min': 1100, 'max': 1900, 'init': 1500},
#     29: {'description': '右眼珠上下移动', 'min': 1100, 'max': 1900, 'init': 1400},
#     30: {'description': '左眼珠左右移动', 'min': 1000, 'max': 2000, 'init': 1580},
#     31: {'description': '右眼珠左右移动', 'min': 1000, 'max': 2000, 'init': 1580},
#     32: {'description': '下颌左右移动', 'min': 280, 'max': 320, 'init': 300},
#     33: {'description': '下颌前后移动', 'min': 330, 'max': 380, 'init': 380},
#     34: {'description': '下颌开合移动', 'min': 260, 'max': 450, 'init': 330},
#     35: {'description': '空位0', 'min': 0, 'max': 1600, 'init': 0},
#     36: {'description': '空位0', 'min': 0, 'max': 1500, 'init': 0},
#     37: {'description': '空位1', 'min': 0, 'max': 430, 'init': 0},
# }

# 新2#头，带皮肤
# control_list = {1:{'description':'鼻子',              'min':1500, 'max':2100, 'init':1500,},
#                 2:{'description':'左眉梢',             'min':1500, 'max':2000, 'init':1500,},
#                 3:{'description':'左眉根上舵机(上下)',  'min':1500, 'max':2000, 'init':1500,},
#                 4:{'description':'左眉根下舵机(左右)',  'min':1000, 'max':1500, 'init':1500,},
#                 5:{'description':'右眉梢',             'min':1000, 'max':1500, 'init':1500,},  # 反向 
#                 6:{'description':'右眉根上舵机',        'min':1000, 'max':1500, 'init':1500,},
#                 7:{'description':'右眉根下舵机',        'min':1500, 'max':2000, 'init':1500,},
#                 8:{'description':'左下眼皮',           'min':1100, 'max':1300, 'init':1300,},
#                 9:{'description':'右下眼皮',           'min':1700, 'max':1900, 'init':1700,},
#                 10:{'description':'左上眼皮',          'min':1400, 'max':1700, 'init':1500,},
#                 11:{'description':'右上眼皮',          'min':1300, 'max':1500, 'init':1500,},
#                 12:{'description':'中上唇左舵机(上下)', 'min':1200, 'max':1600, 'init':1500,}, #1  
#                 13:{'description':'中上唇右舵机(前后)', 'min':1300, 'max':1700, 'init':1500,},
#                 14:{'description':'左上唇舵机',        'min':1500, 'max':2200, 'init':1500,}, #1   
#                 15:{'description':'右上唇舵机',        'min':800, 'max':1500, 'init':1500,}, #1   
#                 # 16:{'description':'中下唇左舵机(前后)', 'min':1300, 'max':1400, 'init':1350,},  #1 
#                 16:{'description':'中下唇左舵机(前后)', 'min':1000, 'max':1500, 'init':1400,},  #1 
#                 17:{'description':'中下唇右舵机(上下)', 'min':1300, 'max':1700, 'init':1500,},
#                 18:{'description':'左下唇舵机',        'min':1100, 'max':1600, 'init':1500,},
#                 19:{'description':'右下唇舵机',        'min':1450, 'max':1950, 'init':1550,},
#                 20:{'description':'左脸上下移动',      'min':1500, 'max':2200, 'init':1500,},
#                 21:{'description':'右脸上下移动',      'min':800, 'max':1500, 'init':1500,},
#                 22:{'description':'左嘴角上舵机上下',      'min':1100, 'max':1700, 'init':1500,},  #1  
#                 23:{'description':'左嘴角下舵机前后',      'min':1000, 'max':1800, 'init':1500,},  #1 
#                 # 22:{'description':'左嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
#                 # 23:{'description':'左嘴角下舵机前后',      'min':1400, 'max':1800, 'init':1500,},  #1 原始限位 
#                 # 24:{'description':'右嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
#                 # 25:{'description':'右嘴角下舵机前后',      'min':1200, 'max':2000, 'init':1500,},  #1 原始限位 
#                 24:{'description':'右嘴角上舵机上下',      'min':1300, 'max':1900, 'init':1500,},  #1
#                 25:{'description':'右嘴角下舵机前后',      'min':1200, 'max':2000, 'init':1500,},  #1
#                 26:{'description':'舌头前后移动',      'min':900, 'max':1500, 'init':1500,},
#                 27:{'description':'舌头弯曲',         'min':1500, 'max':2000, 'init':1600,},
#                 28:{'description':'左眼珠上下移动',    'min':1100, 'max':1900, 'init':1650,},
#                 29:{'description':'右眼珠上下移动',    'min':900, 'max':1700, 'init':1400,},
#                 30:{'description':'左眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
#                 31:{'description':'右眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
#                 32:{'description':'下颌左右移动',      'min':290, 'max':340, 'init':300,},
#                 33:{'description':'下颌前后移动',      'min':350, 'max':400, 'init':400,},
#                 34:{'description':'下颌开合移动',      'min':260, 'max':450, 'init':330,},
#                 # 35:{'description':'空位0',            'min':1300, 'max':1600, 'init':1450,},   
#                 # 36:{'description':'空位0',            'min':1200, 'max':1500, 'init':1450,},   
#                 # 37:{'description':'空位1',            'min':200, 'max':430, 'init':250,},   
#                 35:{'description':'空位0',            'min':0, 'max':1600, 'init':0,},
#                 36:{'description':'空位0',            'min':0, 'max':1500, 'init':0,},
#                 37:{'description':'空位1',            'min':0, 'max':430, 'init':0,},
# }

# 新2#头，带皮肤，修订范围
# control_list = {1:{'description':'鼻子',              'min':1500, 'max':2100, 'init':1500,},
#                 2:{'description':'左眉梢',             'min':1500, 'max':2000, 'init':1500,},
#                 3:{'description':'左眉根上舵机(上下)',  'min':1500, 'max':2000, 'init':1500,},
#                 4:{'description':'左眉根下舵机(左右)',  'min':1000, 'max':1500, 'init':1500,},
#                 5:{'description':'右眉梢',             'min':1000, 'max':1500, 'init':1500,},  # 反向 
#                 6:{'description':'右眉根上舵机',        'min':1000, 'max':1500, 'init':1500,},
#                 7:{'description':'右眉根下舵机',        'min':1500, 'max':2000, 'init':1500,},
#                 8:{'description':'左下眼皮',           'min':1100, 'max':1300, 'init':1300,},
#                 9:{'description':'右下眼皮',           'min':1700, 'max':1900, 'init':1700,},
#                 10:{'description':'左上眼皮',          'min':1400, 'max':1700, 'init':1500,},
#                 11:{'description':'右上眼皮',          'min':1300, 'max':1500, 'init':1500,},
#                 12:{'description':'中上唇左舵机(上下)', 'min':1400, 'max':1600, 'init':1500,}, #1  
#                 13:{'description':'中上唇右舵机(前后)', 'min':1300, 'max':1500, 'init':1500,},
#                 14:{'description':'左上唇舵机',        'min':1800, 'max':2000, 'init':1800,}, #1   
#                 15:{'description':'右上唇舵机',        'min':800, 'max':1500, 'init':1500,}, #1   
#                 # 16:{'description':'中下唇左舵机(前后)', 'min':1300, 'max':1400, 'init':1350,},  #1 
#                 16:{'description':'中下唇左舵机(前后)', 'min':1200, 'max':1400, 'init':1400,},  #1 
#                 17:{'description':'中下唇右舵机(上下)', 'min':1300, 'max':1700, 'init':1500,},
#                 18:{'description':'左下唇舵机',        'min':1100, 'max':1600, 'init':1500,},
#                 19:{'description':'右下唇舵机',        'min':1450, 'max':1950, 'init':1550,},
#                 20:{'description':'左脸上下移动',      'min':1500, 'max':2200, 'init':1500,},
#                 21:{'description':'右脸上下移动',      'min':800, 'max':1500, 'init':1500,},
#                 22:{'description':'左嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1  
#                 23:{'description':'左嘴角下舵机前后',      'min':1000, 'max':1800, 'init':1500,},  #1 
#                 # 22:{'description':'左嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
#                 # 23:{'description':'左嘴角下舵机前后',      'min':1400, 'max':1800, 'init':1500,},  #1 原始限位 
#                 # 24:{'description':'右嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
#                 # 25:{'description':'右嘴角下舵机前后',      'min':1200, 'max':2000, 'init':1500,},  #1 原始限位 
#                 24:{'description':'右嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1
#                 25:{'description':'右嘴角下舵机前后',      'min':1200, 'max':2000, 'init':1500,},  #1
#                 26:{'description':'舌头前后移动',      'min':900, 'max':1500, 'init':1500,},
#                 27:{'description':'舌头弯曲',         'min':1500, 'max':2000, 'init':1600,},
#                 28:{'description':'左眼珠上下移动',    'min':1100, 'max':1900, 'init':1650,},
#                 29:{'description':'右眼珠上下移动',    'min':900, 'max':1700, 'init':1400,},
#                 30:{'description':'左眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
#                 31:{'description':'右眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
#                 32:{'description':'下颌左右移动',      'min':290, 'max':340, 'init':300,},
#                 33:{'description':'下颌前后移动',      'min':350, 'max':400, 'init':400,},
#                 34:{'description':'下颌开合移动',      'min':260, 'max':450, 'init':330,},
#                 # 35:{'description':'空位0',            'min':1300, 'max':1600, 'init':1450,},   
#                 # 36:{'description':'空位0',            'min':1200, 'max':1500, 'init':1450,},   
#                 # 37:{'description':'空位1',            'min':200, 'max':430, 'init':250,},   
#                 35:{'description':'空位0',            'min':0, 'max':1600, 'init':0,},
#                 36:{'description':'空位0',            'min':0, 'max':1500, 'init':0,},
#                 37:{'description':'空位1',            'min':0, 'max':430, 'init':0,},
# }


# 新女式 2号头，带皮肤，原始范围
# control_list = {1:{'description':'鼻子',              'min':1500, 'max':2100, 'init':1500,},
#                 2:{'description':'左眉梢',             'min':1500, 'max':2000, 'init':1500,},
#                 3:{'description':'左眉根上舵机(上下)',  'min':1500, 'max':2000, 'init':1500,},
#                 4:{'description':'左眉根下舵机(左右)',  'min':1000, 'max':1500, 'init':1500,},
#                 5:{'description':'右眉梢',             'min':1000, 'max':1500, 'init':1500,},  # 反向 
#                 6:{'description':'右眉根上舵机',        'min':1000, 'max':1500, 'init':1500,},
#                 7:{'description':'右眉根下舵机',        'min':1500, 'max':2000, 'init':1500,},
#                 8:{'description':'左下眼皮',           'min':1500, 'max':1600, 'init':1500,},
#                 9:{'description':'右下眼皮',           'min':1400, 'max':1500, 'init':1500,},
#                 10:{'description':'左上眼皮',          'min':1000, 'max':1600, 'init':1500,},
#                 11:{'description':'右上眼皮',          'min':1400, 'max':2000, 'init':1500,},
#                 12:{'description':'中上唇左舵机(上下)', 'min':1200, 'max':1600, 'init':1500,}, #1  
#                 13:{'description':'中上唇右舵机(前后)', 'min':1400, 'max':1700, 'init':1500,},
#                 14:{'description':'左上唇舵机',        'min':800, 'max':1500, 'init':1500,}, #1   
#                 15:{'description':'右上唇舵机',        'min':1500, 'max':2200, 'init':1500,}, #1   
#                 # 16:{'description':'中下唇左舵机(前后)', 'min':1300, 'max':1400, 'init':1350,},  #1 
#                 16:{'description':'中下唇左舵机(前后)', 'min':1300, 'max':1500, 'init':1500,},  #1 
#                 17:{'description':'中下唇右舵机(上下)', 'min':1300, 'max':1700, 'init':1500,},
#                 18:{'description':'左下唇舵机',        'min':1300, 'max':1800, 'init':1300,},
#                 19:{'description':'右下唇舵机',        'min':1100, 'max':1500, 'init':1500,},
#                 20:{'description':'左脸上下移动',      'min':1500, 'max':2200, 'init':1500,},
#                 21:{'description':'右脸上下移动',      'min':800, 'max':1500, 'init':1500,},
#                 22:{'description':'左嘴角上舵机上下',      'min':1200, 'max':1600, 'init':1500,},  #1  
#                 23:{'description':'左嘴角下舵机前后',      'min':1000, 'max':1800, 'init':1500,},  #1 
#                 # 22:{'description':'左嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
#                 # 23:{'description':'左嘴角下舵机前后',      'min':1400, 'max':1800, 'init':1500,},  #1 原始限位 
#                 # 24:{'description':'右嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
#                 # 25:{'description':'右嘴角下舵机前后',      'min':1200, 'max':2000, 'init':1500,},  #1 原始限位 
#                 24:{'description':'右嘴角上舵机上下',      'min':1400, 'max':1800, 'init':1500,},  #1
#                 25:{'description':'右嘴角下舵机前后',      'min':1300, 'max':2000, 'init':1500,},  #1
#                 26:{'description':'舌头前后移动',      'min':900, 'max':1500, 'init':1500,},
#                 27:{'description':'舌头弯曲',         'min':1500, 'max':2000, 'init':1600,},
#                 28:{'description':'左眼珠上下移动',    'min':1100, 'max':1600, 'init':1300,},
#                 29:{'description':'右眼珠上下移动',    'min':1400, 'max':1900, 'init':1600,},
#                 30:{'description':'左眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
#                 31:{'description':'右眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
#                 32:{'description':'下颌左右移动',      'min':290, 'max':350, 'init':320,},
#                 33:{'description':'下颌前后移动',      'min':330, 'max':380, 'init':330,},
#                 34:{'description':'下颌开合移动',      'min':380, 'max':500, 'init':400,},
#                 # 35:{'description':'空位0',            'min':1300, 'max':1600, 'init':1450,},   
#                 # 36:{'description':'空位0',            'min':1200, 'max':1500, 'init':1450,},   
#                 # 37:{'description':'空位1',            'min':200, 'max':430, 'init':250,},   
#                 35:{'description':'空位0',            'min':0, 'max':1600, 'init':0,},
#                 36:{'description':'空位0',            'min':0, 'max':1500, 'init':0,},
#                 37:{'description':'空位1',            'min':0, 'max':430, 'init':0,},
# }


# 新女式 2号头，带皮肤，调整范围
control_list = {1:{'description':'鼻子',              'min':1500, 'max':2100, 'init':1500,},
                2:{'description':'左眉梢',             'min':1500, 'max':2000, 'init':1500,},
                3:{'description':'左眉根上下',  'min':1500, 'max':2000, 'init':1500,},
                4:{'description':'左眉根左右',  'min':1000, 'max':1500, 'init':1500,},
                5:{'description':'右眉梢',             'min':1000, 'max':1500, 'init':1500,},  # 反向 
                6:{'description':'右眉根上舵机',        'min':1000, 'max':1500, 'init':1500,},
                7:{'description':'右眉根下舵机',        'min':1500, 'max':2000, 'init':1500,},
                8:{'description':'左下眼皮',           'min':1500, 'max':1600, 'init':1500,},
                9:{'description':'右下眼皮',           'min':1400, 'max':1500, 'init':1500,},
                10:{'description':'左上眼皮',          'min':1000, 'max':1600, 'init':1500,},
                11:{'description':'右上眼皮',          'min':1400, 'max':2000, 'init':1500,},
                12:{'description':'中上唇上下', 'min':1500, 'max':1600, 'init':1500,}, #1  
                13:{'description':'中上唇前后', 'min':1400, 'max':1500, 'init':1500,},
                14:{'description':'左上唇舵机',        'min':1100, 'max':1500, 'init':1500,}, #1   
                15:{'description':'右上唇舵机',        'min':1500, 'max':1900, 'init':1500,}, #1   
                # 16:{'description':'中下唇左舵机(前后)', 'min':1300, 'max':1400, 'init':1350,},  #1 
                16:{'description':'中下唇前后', 'min':1400, 'max':1500, 'init':1500,},  #1 
                17:{'description':'中下唇上下', 'min':1300, 'max':1700, 'init':1500,},
                18:{'description':'左下唇舵机',        'min':1300, 'max':1800, 'init':1300,},
                19:{'description':'右下唇舵机',        'min':1100, 'max':1500, 'init':1500,},
                20:{'description':'左脸上下移动',      'min':1500, 'max':2200, 'init':1500,},
                21:{'description':'右脸上下移动',      'min':800, 'max':1500, 'init':1500,},
                22:{'description':'左嘴角上下',      'min':1400, 'max':1600, 'init':1400,},  #1  
                23:{'description':'左嘴角前后',      'min':1300, 'max':2000, 'init':1500,},  #1 
                # 22:{'description':'左嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
                # 23:{'description':'左嘴角下舵机前后',      'min':1400, 'max':1800, 'init':1500,},  #1 原始限位 
                # 24:{'description':'右嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
                # 25:{'description':'右嘴角下舵机前后',      'min':1200, 'max':2000, 'init':1500,},  #1 原始限位 
                24:{'description':'右嘴角上下',      'min':1600, 'max':1800, 'init':1600,},  #1
                25:{'description':'右嘴角前后',      'min':1300, 'max':1650, 'init':1500,},  #1
                26:{'description':'舌头前后移动',      'min':900, 'max':1500, 'init':1500,},
                27:{'description':'舌头弯曲',         'min':1500, 'max':2000, 'init':1600,},
                28:{'description':'左眼珠上下移动',    'min':1100, 'max':1600, 'init':1300,},
                29:{'description':'右眼珠上下移动',    'min':1400, 'max':1900, 'init':1600,},
                30:{'description':'左眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
                31:{'description':'右眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
                32:{'description':'下颌左右移动',      'min':290, 'max':350, 'init':320,},
                33:{'description':'下颌前后移动',      'min':330, 'max':380, 'init':330,},
                34:{'description':'下颌开合移动',      'min':380, 'max':500, 'init':400,},
                # 35:{'description':'空位0',            'min':1300, 'max':1600, 'init':1450,},   
                # 36:{'description':'空位0',            'min':1200, 'max':1500, 'init':1450,},   
                # 37:{'description':'空位1',            'min':200, 'max':430, 'init':250,},   
                35:{'description':'空位0',            'min':0, 'max':1600, 'init':0,},
                36:{'description':'空位0',            'min':0, 'max':1500, 'init':0,},
                37:{'description':'空位1',            'min':0, 'max':430, 'init':0,},
}


# # v2.0 男头带脖子，带皮肤，周五演示
# control_list = {1:{'description':'鼻子',              'min':1500, 'max':2100, 'init':1500,},
#                 2:{'description':'左眉梢',             'min':1500, 'max':2000, 'init':1500,},   
#                 3:{'description':'左眉根上舵机(上下)',  'min':1500, 'max':2000, 'init':1500,},   
#                 4:{'description':'左眉根下舵机(左右)',  'min':1000, 'max':1500, 'init':1500,},   
#                 5:{'description':'右眉梢',             'min':1000, 'max':1500, 'init':1500,},   
#                 6:{'description':'右眉根上舵机',        'min':1000, 'max':1500, 'init':1500,},   
#                 7:{'description':'右眉根下舵机',        'min':1500, 'max':2000, 'init':1500,},   
#                 8:{'description':'左下眼皮',           'min':1300, 'max':1800, 'init':1400,},   
#                 9:{'description':'右下眼皮',           'min':1250, 'max':1500, 'init':1450,},   
#                 10:{'description':'左上眼皮',          'min':1200, 'max':1900, 'init':1500,},   
#                 11:{'description':'右上眼皮',          'min':1300, 'max':2000, 'init':1500,},   
#                 12:{'description':'中上唇左舵机(上下)', 'min':1200, 'max':1600, 'init':1500,},   
#                 13:{'description':'中上唇右舵机(前后)', 'min':1300, 'max':1700, 'init':1500,},   
#                 14:{'description':'左上唇舵机',        'min':1500, 'max':2200, 'init':1500,},   
#                 15:{'description':'右上唇舵机',        'min':800, 'max':1500, 'init':1500,},   
#                 16:{'description':'中下唇左舵机(前后)', 'min':1000, 'max':1500, 'init':1400,},   
#                 17:{'description':'中下唇右舵机(上下)', 'min':1300, 'max':1700, 'init':1500,},   
#                 18:{'description':'左下唇舵机',        'min':1100, 'max':1600, 'init':1500,},   
#                 19:{'description':'右下唇舵机',        'min':1450, 'max':1950, 'init':1500,},   
#                 20:{'description':'左脸上下移动',      'min':800, 'max':1500, 'init':1500,},   
#                 21:{'description':'右脸上下移动',      'min':1500, 'max':2200, 'init':1500,},   
#                 22:{'description':'左嘴角上舵机',      'min':1100, 'max':1700, 'init':1500,},   
#                 23:{'description':'左嘴角下舵机',      'min':1000, 'max':1800, 'init':1500,},   
#                 24:{'description':'右嘴角上舵机',      'min':1300, 'max':1900, 'init':1500,},   
#                 25:{'description':'右嘴角下舵机',      'min':1200, 'max':2000, 'init':1500,},   
#                 26:{'description':'舌头前后移动',      'min':900, 'max':1500, 'init':1500,},   
#                 27:{'description':'舌头弯曲',         'min':1500, 'max':2000, 'init':1600,},   
#                 28:{'description':'左眼珠上下移动',    'min':1100, 'max':1900, 'init':1750,},   
#                 29:{'description':'右眼珠上下移动',    'min':900, 'max':1700, 'init':1250,},   
#                 30:{'description':'左眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},   
#                 31:{'description':'右眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},   
#                 32:{'description':'下颌左右移动',      'min':280, 'max':320, 'init':300,},   
#                 33:{'description':'下颌前后移动',      'min':330, 'max':380, 'init':380,},   
#                 34:{'description':'下颌开合移动',      'min':260, 'max':450, 'init':330,},   
#                 # 35:{'description':'空位0',            'min':1300, 'max':1600, 'init':1450,},   
#                 # 36:{'description':'空位0',            'min':1200, 'max':1500, 'init':1450,},   
#                 # 37:{'description':'空位1',            'min':200, 'max':430, 'init':250,},   
#                 35:{'description':'空位0',            'min':0, 'max':1600, 'init':0,},   
#                 36:{'description':'空位0',            'min':0, 'max':1500, 'init':0,},   
#                 37:{'description':'空位1',            'min':0, 'max':430, 'init':0,}, 
#                    }

# 新女式 2号头，带皮肤，调整范围, 周五演示
# control_list = {1:{'description':'鼻子',              'min':1500, 'max':2100, 'init':1500,},
#                 2:{'description':'左眉梢',             'min':1500, 'max':2000, 'init':1500,},
#                 3:{'description':'左眉根上下',  'min':1500, 'max':2000, 'init':1500,},
#                 4:{'description':'左眉根左右',  'min':1000, 'max':1500, 'init':1500,},
#                 5:{'description':'右眉梢',             'min':1000, 'max':1500, 'init':1500,},  # 反向 
#                 6:{'description':'右眉根上舵机',        'min':1000, 'max':1500, 'init':1500,},
#                 7:{'description':'右眉根下舵机',        'min':1500, 'max':2000, 'init':1500,},
#                 8:{'description':'左下眼皮',           'min':1500, 'max':1600, 'init':1600,},
#                 9:{'description':'右下眼皮',           'min':1400, 'max':1500, 'init':1400,},
#                 10:{'description':'左上眼皮',          'min':1000, 'max':1600, 'init':1600,},
#                 11:{'description':'右上眼皮',          'min':1500, 'max':2000, 'init':1500,},
#                 12:{'description':'中上唇上下', 'min':1500, 'max':1600, 'init':1500,}, #1  
#                 13:{'description':'中上唇前后', 'min':1400, 'max':1500, 'init':1500,},
#                 14:{'description':'左上唇舵机',        'min':1200, 'max':1500, 'init':1500,}, #1   
#                 15:{'description':'右上唇舵机',        'min':1500, 'max':1900, 'init':1500,}, #1   
#                 # 16:{'description':'中下唇左舵机(前后)', 'min':1300, 'max':1400, 'init':1350,},  #1 
#                 16:{'description':'中下唇前后', 'min':1400, 'max':1600, 'init':1600,},  #1 
#                 17:{'description':'中下唇上下', 'min':1300, 'max':1700, 'init':1500,},
#                 18:{'description':'左下唇舵机',        'min':1300, 'max':1800, 'init':1300,},
#                 19:{'description':'右下唇舵机',        'min':1100, 'max':1500, 'init':1500,},
#                 20:{'description':'左脸上下移动',      'min':1500, 'max':2200, 'init':1500,},
#                 21:{'description':'右脸上下移动',      'min':800, 'max':1500, 'init':1500,},
#                 22:{'description':'左嘴角上下',      'min':1400, 'max':1600, 'init':1400,},  #1  
#                 23:{'description':'左嘴角前后',      'min':1300, 'max':2000, 'init':1680,},  #1 
#                 # 22:{'description':'左嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
#                 # 23:{'description':'左嘴角下舵机前后',      'min':1400, 'max':1800, 'init':1500,},  #1 原始限位 
#                 # 24:{'description':'右嘴角上舵机上下',      'min':1300, 'max':1700, 'init':1500,},  #1 原始限位 
#                 # 25:{'description':'右嘴角下舵机前后',      'min':1200, 'max':2000, 'init':1500,},  #1 原始限位 
#                 24:{'description':'右嘴角上下',      'min':1600, 'max':1800, 'init':1600,},  #1
#                 25:{'description':'右嘴角前后',      'min':1300, 'max':1650, 'init':1500,},  #1
#                 26:{'description':'舌头前后移动',      'min':900, 'max':1500, 'init':1500,},
#                 27:{'description':'舌头弯曲',         'min':1500, 'max':2000, 'init':1600,},
#                 # 28:{'description':'左眼珠上下移动',    'min':1100, 'max':1600, 'init':1300,}, # 原始限位
#                 28:{'description':'左眼珠上下移动',    'min':1200, 'max':1450, 'init':1300,},
#                 # 29:{'description':'右眼珠上下移动',    'min':1400, 'max':1900, 'init':1600,},   # 原始限位
#                 29:{'description':'右眼珠上下移动',    'min':1490, 'max':1750, 'init':1600,},
#                 # 30:{'description':'左眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},  # 原始限位
#                 30:{'description':'左眼珠左右移动',    'min':1200, 'max':1800, 'init':1580,},
#                 # 31:{'description':'右眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},  # 原始限位
#                 31:{'description':'右眼珠左右移动',    'min':1200, 'max':1800, 'init':1580,},
#                 32:{'description':'下颌左右移动',      'min':290, 'max':350, 'init':320,},
#                 33:{'description':'下颌前后移动',      'min':330, 'max':380, 'init':330,},
#                 # 34:{'description':'下颌开合移动',      'min':400, 'max':500, 'init':400,},
#                 34:{'description':'下颌开合移动',      'min':400, 'max':470, 'init':400,},
#                 # 35:{'description':'空位0',            'min':1300, 'max':1600, 'init':1450,},   
#                 # 36:{'description':'空位0',            'min':1200, 'max':1500, 'init':1450,},   
#                 # 37:{'description':'空位1',            'min':200, 'max':430, 'init':250,},   
#                 35:{'description':'空位0',            'min':0, 'max':1600, 'init':0,},
#                 36:{'description':'空位0',            'min':0, 'max':1500, 'init':0,},
#                 37:{'description':'空位1',            'min':0, 'max':430, 'init':0,},
# }


# 新女1#头，带皮肤，修订范围, 20260204,第三批更新
control_list = {1:{'description':'鼻子',              'min':1500, 'max':2100, 'init':1500,},
                2:{'description':'左眉梢',             'min':1500, 'max':2000, 'init':1500,},
                3:{'description':'左眉根上舵机(上下)',  'min':1500, 'max':1850, 'init':1500,},
                4:{'description':'左眉根下舵机(左右)',  'min':1100, 'max':1500, 'init':1500,},
                5:{'description':'右眉梢',             'min':1000, 'max':1500, 'init':1500,},  # 反向 
                6:{'description':'右眉根上舵机',        'min':1000, 'max':1500, 'init':1500,},
                7:{'description':'右眉根下舵机',        'min':1500, 'max':2000, 'init':1500,},
                8:{'description':'左下眼皮',           'min':1500, 'max':1600, 'init':1600,},
                9:{'description':'右下眼皮',           'min':1400, 'max':1500, 'init':1400,},
                10:{'description':'左上眼皮',          'min':1000, 'max':1700, 'init':1500,},
                11:{'description':'右上眼皮',          'min':1300, 'max':1900, 'init':1500,},
                # 12:{'description':'中上唇上下', 'min':1750, 'max':1900, 'init':1750,}, #1  
                12:{'description':'中上唇上下', 'min':1500, 'max':1900, 'init':1750,}, #1 原始限位  
                13:{'description':'中上唇前后', 'min':1400, 'max':1500, 'init':1500,},
                # 13:{'description':'中上唇前后', 'min':1480, 'max':1500, 'init':1500,}, # 0306_add_mout_close,
                # 13:{'description':'中上唇前后', 'min':1400, 'max':1600, 'init':1500,}, #  原始限位 
                14:{'description':'左上唇上下',        'min':1200, 'max':1400, 'init':1400,}, #1   
                15:{'description':'右上唇上下',        'min':1650, 'max':1850, 'init':1650,}, #1   
                # 16:{'description':'中下唇左舵机(前后)', 'min':1300, 'max':1400, 'init':1350,},  #1 
                16:{'description':'中下唇前后', 'min':1400, 'max':1500, 'init':1500,},  #1 
                # 16:{'description':'中下唇前后', 'min':1480, 'max':1500, 'init':1500,},  # 0306_add_mout_close,
                # 16:{'description':'中下唇前后', 'min':1300, 'max':1500, 'init':1500,},  #1 原始限位 
                17:{'description':'中下唇上下', 'min':1400, 'max':1700, 'init':1400,},
                18:{'description':'左下唇上下',        'min':1500, 'max':1800, 'init':1500,},
                19:{'description':'右下唇上下',        'min':1200, 'max':1500, 'init':1500,},
                20:{'description':'左脸上下移动',      'min':1500, 'max':2200, 'init':1500,},
                21:{'description':'右脸上下移动',      'min':800, 'max':1500, 'init':1500,},
                # 22:{'description':'左嘴角上下',      'min':1450, 'max':1525, 'init':1450,},  #1  
                22:{'description':'左嘴角上下',      'min':1200, 'max':1600, 'init':1450,},  #1 原始限位   
                23:{'description':'左嘴角前后',      'min':1650, 'max':2000, 'init':1800,},  #1 
                # 23:{'description':'左嘴角前后',      'min':1300, 'max':2000, 'init':1800,},  #1 原始限位  
                # 24:{'description':'右嘴角上下',      'min':1525, 'max':1650, 'init':1650,},  #1
                24:{'description':'右嘴角上下',      'min':1400, 'max':1800, 'init':1650,},  #1 原始限位 
                25:{'description':'右嘴角前后',      'min':1100, 'max':1500, 'init':1300,},  #1
                # 25:{'description':'右嘴角前后',      'min':1100, 'max':1900, 'init':1300,},  #1 原始限位 
                26:{'description':'舌头前后移动',      'min':900, 'max':1500, 'init':1500,},
                27:{'description':'舌头弯曲',         'min':1500, 'max':2000, 'init':1600,},
                28:{'description':'左眼珠上下移动',    'min':1100, 'max':1900, 'init':1300,},
                29:{'description':'右眼珠上下移动',    'min':1100, 'max':1900, 'init':1650,},
                30:{'description':'左眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
                31:{'description':'右眼珠左右移动',    'min':1000, 'max':2000, 'init':1580,},
                32:{'description':'下颌左右移动',      'min':290, 'max':350, 'init':290,},
                33:{'description':'下颌前后移动',      'min':330, 'max':380, 'init':380,},
                34:{'description':'下颌开合移动',      'min':360, 'max':400, 'init':360,},  # 0126_1
                # 34:{'description':'下颌开合移动',      'min':360, 'max':366, 'init':360,},  # 0306_add_mouth_close
                # 34:{'description':'下颌开合移动',      'min':340, 'max':470, 'init':360,},  # 0126_1 原始限位 
                # 34:{'description':'下颌开合移动',      'min':360, 'max':380, 'init':360,},    # 0128_mouth_close
                # 35:{'description':'空位0',            'min':1300, 'max':1600, 'init':1450,},   
                # 36:{'description':'空位0',            'min':1200, 'max':1500, 'init':1450,},   
                # 37:{'description':'空位1',            'min':200, 'max':430, 'init':250,},   
                35:{'description':'空位0',            'min':0, 'max':1600, 'init':0,},
                36:{'description':'空位0',            'min':0, 'max':1500, 'init':0,},
                37:{'description':'空位1',            'min':0, 'max':430, 'init':0,},
}



# # 2.0 小妹使用的仿生人头，带皮肤，修订范围, 20260407
# control_list = {1:{'description':'鼻子',                'min':1500, 'max':2100, 'init':1500,},
#                 2:{'description':'左眉梢',              'min':1500, 'max':2000, 'init':1500,},
#                 3:{'description':'左眉根上舵机(上下)',    'min':1500, 'max':1850, 'init':1500,},
#                 4:{'description':'左眉根下舵机(左右)',    'min':1100, 'max':1500, 'init':1500,},
#                 5:{'description':'右眉梢',              'min':1000, 'max':1500, 'init':1500,},
#                 6:{'description':'右眉根上舵机',         'min':1000, 'max':1500, 'init':1500,},
#                 7:{'description':'右眉根下舵机',         'min':1500, 'max':2000, 'init':1500,},
#                 8:{'description':'左下眼皮',            'min':1500, 'max':1700, 'init':1600,},
#                 9:{'description':'右下眼皮',            'min':1300, 'max':1500, 'init':1450,},
#                 10:{'description':'左上眼皮',           'min':1100, 'max':1800, 'init':1800,},
#                 11:{'description':'右上眼皮',           'min':1100, 'max':1800, 'init':1100,},
#                 12:{'description':'中上唇上下',         'min':1750, 'max':1900, 'init':1750,},  
#                 13:{'description':'中上唇前后',         'min':1400, 'max':1500, 'init':1500,},
#                 14:{'description':'左上唇上下',         'min':1200, 'max':1400, 'init':1400,},   
#                 15:{'description':'右上唇上下',         'min':1650, 'max':1850, 'init':1650,},   
#                 16:{'description':'中下唇前后',         'min':1400, 'max':1500, 'init':1500,},
#                 17:{'description':'中下唇上下',         'min':1400, 'max':1700, 'init':1400,},
#                 18:{'description':'左下唇上下',         'min':1500, 'max':1800, 'init':1500,},
#                 19:{'description':'右下唇上下',         'min':1200, 'max':1500, 'init':1500,},
#                 20:{'description':'左脸上下移动',       'min':1500, 'max':2200, 'init':1500,},
#                 21:{'description':'右脸上下移动',       'min':800, 'max':1500, 'init':1500,},
#                 22:{'description':'左嘴角上下',         'min':1200, 'max':1600, 'init':1450,},    
#                 23:{'description':'左嘴角前后',         'min':1650, 'max':2000, 'init':1800,}, 
#                 24:{'description':'右嘴角上下',         'min':1400, 'max':1800, 'init':1650,}, 
#                 25:{'description':'右嘴角前后',         'min':1100, 'max':1500, 'init':1300,},
#                 26:{'description':'舌头前后移动',       'min':900, 'max':1500, 'init':1500,},
#                 27:{'description':'舌头弯曲',          'min':1500, 'max':2000, 'init':1600,},
#                 # 28:{'description':'左眼珠上下移动',     'min':1100, 'max':1900, 'init':1300,},
#                 # 29:{'description':'右眼珠上下移动',     'min':1100, 'max':1900, 'init':1650,},
#                 # 28:{'description':'左眼珠上下移动',     'min':1250, 'max':1450, 'init':1350,}, # 左眼珠上下限位修改 长直发
#                 # 29:{'description':'右眼珠上下移动',     'min':1550, 'max':1750, 'init':1650,}, # 右眼珠上下限位修改 长直发
#                 28:{'description':'左眼珠上下移动',     'min':1100, 'max':1350, 'init':1200,}, # 左眼珠上下限位修改 黄齐肩发
#                 29:{'description':'右眼珠上下移动',     'min':1600, 'max':1850, 'init':1700,}, # 右眼珠上下限位修改 黄齐肩发
#                 # 30:{'description':'左眼珠左右移动',     'min':1000, 'max':2000, 'init':1580,}, # 左眼珠左右限位修改 长直发
#                 # 31:{'description':'右眼珠左右移动',     'min':1000, 'max':2000, 'init':1580,}, # 右眼珠左右限位修改 长直发
#                 30:{'description':'左眼珠左右移动',     'min':1200, 'max':2000, 'init':1600,},# 左眼珠左右限位修改 黄齐肩发
#                 31:{'description':'右眼珠左右移动',     'min':1000, 'max':1800, 'init':1400,},# 右眼珠左右限位修改 黄齐肩发
#                 32:{'description':'下颌左右移动',      'min':290, 'max':350, 'init':290,},
#                 33:{'description':'下颌前后移动',      'min':330, 'max':380, 'init':380,},
#                 34:{'description':'下颌开合移动',      'min':360, 'max':420, 'init':360,}, 
#                 35:{'description':'空位0',            'min':0, 'max':1600, 'init':0,},
#                 36:{'description':'空位0',            'min':0, 'max':1500, 'init':0,},
#                 37:{'description':'空位1',            'min':0, 'max':430, 'init':0,},
# }