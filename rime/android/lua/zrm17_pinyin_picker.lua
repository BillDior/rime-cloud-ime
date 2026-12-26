-- SPDX-License-Identifier: GPL-3.0-or-later
-- 自然码 17 键逐音选择（选音 / 换音 / 解锁 / 单字）插件
--
-- 设计原理：
-- 1. zrm_17key.schema.yaml 同时保留：
--    - 无下划线的 17 键折叠码（例如 bi = bi/ni/bo/nuo），保证日常盲打流畅
--    - 带下划线的 26 键自然码精确码（例如 n_i = ni，b_i = bi，b_o = bo，n_o = nuo）
-- 2. 连打时只更新拼写提示与第 0 行编号，不替换手指下方的键盘视图。
-- 3. F3 展开拼音名，F5-F8 逐音锁定（包括只有一个读音的音节）。
--    Shift+F3 将光标暂移到首个未确认音节末尾，供用户单独选字。
-- 4. F1/F2 切换目标，F9/退格撤销锁定，F10-F12 切换布局。

local kAccepted, kNoop = 1, 2

-- 由脚本基于 413 个标准普通话音节 + rime-ice 8105 字频生成
local ZRM17_SYLLABLES = {
  ["aa"] = {{"a","aa"}},
  ["ab"] = {{"an","an"}},
  ["ah"] = {{"ang","ah"}},
  ["ai"] = {{"ai","ai"}, {"ao","ao"}},
  ["aj"] = {{"an","aj"}, {"ao","ak"}},
  ["al"] = {{"ai","al"}},
  ["ba"] = {{"na","na"}, {"ba","ba"}},
  ["bb"] = {{"nin","nn"}, {"bin","bn"}, {"nou","nb"}},
  ["bf"] = {{"ben","bf"}, {"beng","bg"}, {"nen","nf"}, {"neng","ng"}},
  ["bh"] = {{"bang","bh"}, {"nang","nh"}},
  ["bi"] = {{"bi","bi"}, {"ni","ni"}, {"bo","bo"}, {"nuo","no"}},
  ["bj"] = {{"ban","bj"}, {"bao","bk"}, {"nan","nj"}, {"nao","nk"}},
  ["bl"] = {{"bai","bl"}, {"nai","nl"}},
  ["bm"] = {{"bian","bm"}, {"nian","nm"}},
  ["bp"] = {{"nun","np"}},
  ["bq"] = {{"niu","nq"}},
  ["br"] = {{"nuan","nr"}, {"nue","nt"}},
  ["bs"] = {{"nong","ns"}, {"niang","nd"}},
  ["bv"] = {{"nv","nv"}},
  ["bw"] = {{"ne","ne"}},
  ["bx"] = {{"bie","bx"}, {"biao","bc"}, {"niao","nc"}, {"nie","nx"}},
  ["by"] = {{"bu","bu"}, {"bing","by"}, {"nu","nu"}, {"ning","ny"}},
  ["bz"] = {{"bei","bz"}, {"nei","nz"}},
  ["fa"] = {{"fa","fa"}, {"ga","ga"}},
  ["fb"] = {{"gou","gb"}, {"fou","fb"}},
  ["ff"] = {{"feng","fg"}, {"fen","ff"}, {"gen","gf"}, {"geng","gg"}},
  ["fh"] = {{"fang","fh"}, {"gang","gh"}},
  ["fi"] = {{"guo","go"}, {"fo","fo"}},
  ["fj"] = {{"gan","gj"}, {"fan","fj"}, {"gao","gk"}},
  ["fl"] = {{"gai","gl"}},
  ["fp"] = {{"gun","gp"}},
  ["fr"] = {{"guan","gr"}},
  ["fs"] = {{"gong","gs"}, {"guang","gd"}},
  ["fv"] = {{"gui","gv"}},
  ["fw"] = {{"ge","ge"}, {"gua","gw"}},
  ["fx"] = {{"fiao","fc"}},
  ["fy"] = {{"fu","fu"}, {"gu","gu"}, {"guai","gy"}},
  ["fz"] = {{"fei","fz"}, {"gei","gz"}},
  ["ha"] = {{"ha","ha"}},
  ["hb"] = {{"hou","hb"}},
  ["hf"] = {{"hen","hf"}, {"heng","hg"}},
  ["hh"] = {{"hang","hh"}},
  ["hi"] = {{"huo","ho"}},
  ["hj"] = {{"hao","hk"}, {"han","hj"}},
  ["hl"] = {{"hai","hl"}},
  ["hp"] = {{"hun","hp"}},
  ["hr"] = {{"huan","hr"}},
  ["hs"] = {{"huang","hd"}, {"hong","hs"}},
  ["hv"] = {{"hui","hv"}},
  ["hw"] = {{"he","he"}, {"hua","hw"}},
  ["hy"] = {{"hu","hu"}, {"huai","hy"}},
  ["hz"] = {{"hei","hz"}},
  ["ia"] = {{"cha","ia"}},
  ["ib"] = {{"chou","ib"}, {"ou","ob"}},
  ["if"] = {{"cheng","ig"}, {"chen","if"}},
  ["ih"] = {{"chang","ih"}},
  ["ii"] = {{"o","oo"}, {"chi","ii"}, {"chuo","io"}},
  ["ij"] = {{"chao","ik"}, {"chan","ij"}},
  ["il"] = {{"chai","il"}},
  ["ip"] = {{"chun","ip"}},
  ["ir"] = {{"chuan","ir"}},
  ["is"] = {{"chong","is"}, {"chuang","id"}},
  ["iv"] = {{"chui","iv"}},
  ["iw"] = {{"che","ie"}, {"chua","iw"}},
  ["iy"] = {{"chu","iu"}, {"ou","ou"}, {"chuai","iy"}},
  ["ja"] = {{"ka","ka"}},
  ["jb"] = {{"jin","jn"}, {"kou","kb"}},
  ["jf"] = {{"ken","kf"}, {"keng","kg"}},
  ["jh"] = {{"kang","kh"}},
  ["ji"] = {{"ji","ji"}, {"kuo","ko"}},
  ["jj"] = {{"kan","kj"}, {"kao","kk"}},
  ["jl"] = {{"kai","kl"}},
  ["jm"] = {{"jian","jm"}},
  ["jp"] = {{"jun","jp"}, {"kun","kp"}},
  ["jq"] = {{"jiu","jq"}},
  ["jr"] = {{"jue","jt"}, {"juan","jr"}, {"kuan","kr"}},
  ["js"] = {{"jiang","jd"}, {"kong","ks"}, {"kuang","kd"}, {"jiong","js"}},
  ["jv"] = {{"ju","jv"}, {"kui","kv"}},
  ["jw"] = {{"jia","jw"}, {"ke","ke"}, {"kua","kw"}},
  ["jx"] = {{"jie","jx"}, {"jiao","jc"}},
  ["jy"] = {{"jing","jy"}, {"ju","ju"}, {"kuai","ky"}, {"ku","ku"}},
  ["jz"] = {{"kei","kz"}},
  ["la"] = {{"la","la"}},
  ["lb"] = {{"lin","ln"}, {"lou","lb"}},
  ["lf"] = {{"leng","lg"}},
  ["lh"] = {{"lang","lh"}},
  ["li"] = {{"li","li"}, {"luo","lo"}, {"lo","lo"}},
  ["lj"] = {{"lao","lk"}, {"lan","lj"}},
  ["ll"] = {{"lai","ll"}},
  ["lm"] = {{"lian","lm"}},
  ["lp"] = {{"lun","lp"}},
  ["lq"] = {{"liu","lq"}},
  ["lr"] = {{"luan","lr"}, {"lue","lt"}},
  ["ls"] = {{"liang","ld"}, {"long","ls"}},
  ["lv"] = {{"lv","lv"}},
  ["lw"] = {{"le","le"}, {"lia","lw"}},
  ["lx"] = {{"liao","lc"}, {"lie","lx"}},
  ["ly"] = {{"ling","ly"}, {"lu","lu"}},
  ["lz"] = {{"lei","lz"}},
  ["ma"] = {{"ma","ma"}},
  ["mb"] = {{"min","mn"}, {"mou","mb"}},
  ["mf"] = {{"meng","mg"}, {"men","mf"}},
  ["mh"] = {{"mang","mh"}},
  ["mi"] = {{"mo","mo"}, {"mi","mi"}},
  ["mj"] = {{"man","mj"}, {"mao","mk"}},
  ["ml"] = {{"mai","ml"}},
  ["mm"] = {{"mian","mm"}},
  ["mq"] = {{"miu","mq"}},
  ["mw"] = {{"me","me"}},
  ["mx"] = {{"miao","mc"}, {"mie","mx"}},
  ["my"] = {{"ming","my"}, {"mu","mu"}},
  ["mz"] = {{"mei","mz"}},
  ["pa"] = {{"pa","pa"}},
  ["pb"] = {{"pin","pn"}, {"pou","pb"}},
  ["pf"] = {{"peng","pg"}, {"pen","pf"}},
  ["ph"] = {{"pang","ph"}},
  ["pi"] = {{"po","po"}, {"pi","pi"}},
  ["pj"] = {{"pao","pk"}, {"pan","pj"}},
  ["pl"] = {{"pai","pl"}},
  ["pm"] = {{"pian","pm"}},
  ["px"] = {{"piao","pc"}, {"pie","px"}},
  ["py"] = {{"ping","py"}, {"pu","pu"}},
  ["pz"] = {{"pei","pz"}},
  ["qb"] = {{"qin","qn"}},
  ["qi"] = {{"qi","qi"}},
  ["qm"] = {{"qian","qm"}},
  ["qp"] = {{"qun","qp"}},
  ["qq"] = {{"qiu","qq"}},
  ["qr"] = {{"que","qt"}, {"quan","qr"}},
  ["qs"] = {{"qiang","qd"}, {"qiong","qs"}},
  ["qv"] = {{"qu","qv"}},
  ["qw"] = {{"qia","qw"}},
  ["qx"] = {{"qie","qx"}, {"qiao","qc"}},
  ["qy"] = {{"qing","qy"}, {"qu","qu"}},
  ["ra"] = {{"ta","ta"}},
  ["rb"] = {{"tou","tb"}, {"rou","rb"}},
  ["rf"] = {{"ren","rf"}, {"reng","rg"}, {"teng","tg"}},
  ["rh"] = {{"rang","rh"}, {"tang","th"}},
  ["ri"] = {{"ti","ti"}, {"ri","ri"}, {"tuo","to"}, {"ruo","ro"}},
  ["rj"] = {{"ran","rj"}, {"tan","tj"}, {"tao","tk"}, {"rao","rk"}},
  ["rl"] = {{"tai","tl"}},
  ["rm"] = {{"tian","tm"}},
  ["rp"] = {{"tun","tp"}, {"run","rp"}},
  ["rr"] = {{"tuan","tr"}, {"ruan","rr"}},
  ["rs"] = {{"tong","ts"}, {"rong","rs"}},
  ["rv"] = {{"tui","tv"}, {"rui","rv"}},
  ["rw"] = {{"te","te"}, {"re","re"}, {"rua","rw"}},
  ["rx"] = {{"tiao","tc"}, {"tie","tx"}},
  ["ry"] = {{"ru","ru"}, {"ting","ty"}, {"tu","tu"}},
  ["rz"] = {{"tei","tz"}},
  ["sa"] = {{"da","da"}, {"sa","sa"}},
  ["sb"] = {{"dou","db"}, {"sou","sb"}},
  ["sf"] = {{"deng","dg"}, {"sen","sf"}, {"seng","sg"}, {"den","df"}},
  ["sh"] = {{"dang","dh"}, {"sang","sh"}},
  ["si"] = {{"di","di"}, {"si","si"}, {"duo","do"}, {"suo","so"}},
  ["sj"] = {{"dao","dk"}, {"dan","dj"}, {"san","sj"}, {"sao","sk"}},
  ["sl"] = {{"dai","dl"}, {"sai","sl"}},
  ["sm"] = {{"dian","dm"}},
  ["sp"] = {{"dun","dp"}, {"sun","sp"}},
  ["sq"] = {{"diu","dq"}},
  ["sr"] = {{"duan","dr"}, {"suan","sr"}},
  ["ss"] = {{"dong","ds"}, {"song","ss"}},
  ["sv"] = {{"dui","dv"}, {"sui","sv"}},
  ["sw"] = {{"de","de"}, {"se","se"}, {"dia","dw"}},
  ["sx"] = {{"diao","dc"}, {"die","dx"}},
  ["sy"] = {{"ding","dy"}, {"du","du"}, {"su","su"}},
  ["sz"] = {{"dei","dz"}},
  ["va"] = {{"zha","va"}},
  ["vb"] = {{"zhou","vb"}},
  ["vf"] = {{"zheng","vg"}, {"zhen","vf"}},
  ["vh"] = {{"zhang","vh"}},
  ["vi"] = {{"zhi","vi"}, {"zhuo","vo"}},
  ["vj"] = {{"zhao","vk"}, {"zhan","vj"}},
  ["vl"] = {{"zhai","vl"}},
  ["vp"] = {{"zhun","vp"}},
  ["vr"] = {{"zhuan","vr"}},
  ["vs"] = {{"zhong","vs"}, {"zhuang","vd"}},
  ["vv"] = {{"zhui","vv"}},
  ["vw"] = {{"zhe","ve"}, {"zhua","vw"}},
  ["vy"] = {{"zhu","vu"}, {"zhuai","vy"}},
  ["vz"] = {{"zhei","vz"}},
  ["wa"] = {{"wa","wa"}},
  ["wb"] = {{"en","en"}},
  ["wf"] = {{"en","ef"}, {"eng","eg"}, {"wen","wf"}, {"weng","wg"}},
  ["wh"] = {{"wang","wh"}},
  ["wi"] = {{"wo","wo"}, {"ei","ei"}},
  ["wj"] = {{"wan","wj"}},
  ["wl"] = {{"wai","wl"}},
  ["wr"] = {{"er","er"}},
  ["ww"] = {{"e","ee"}},
  ["wy"] = {{"wu","wu"}},
  ["wz"] = {{"wei","wz"}, {"ei","ez"}},
  ["xa"] = {{"ca","ca"}},
  ["xb"] = {{"xin","xn"}, {"cou","cb"}},
  ["xf"] = {{"ceng","cg"}, {"cen","cf"}},
  ["xh"] = {{"cang","ch"}},
  ["xi"] = {{"xi","xi"}, {"ci","ci"}, {"cuo","co"}},
  ["xj"] = {{"can","cj"}, {"cao","ck"}},
  ["xl"] = {{"cai","cl"}},
  ["xm"] = {{"xian","xm"}},
  ["xp"] = {{"xun","xp"}, {"cun","cp"}},
  ["xq"] = {{"xiu","xq"}},
  ["xr"] = {{"xue","xt"}, {"xuan","xr"}, {"cuan","cr"}},
  ["xs"] = {{"xiang","xd"}, {"cong","cs"}, {"xiong","xs"}},
  ["xv"] = {{"xu","xv"}, {"cui","cv"}},
  ["xw"] = {{"xia","xw"}, {"ce","ce"}},
  ["xx"] = {{"xiao","xc"}, {"xie","xx"}},
  ["xy"] = {{"xing","xy"}, {"xu","xu"}, {"cu","cu"}},
  ["ya"] = {{"ya","ya"}, {"sha","ua"}},
  ["yb"] = {{"you","yb"}, {"shou","ub"}, {"yin","yn"}},
  ["yf"] = {{"shen","uf"}, {"sheng","ug"}},
  ["yh"] = {{"shang","uh"}, {"yang","yh"}},
  ["yi"] = {{"shi","ui"}, {"yi","yi"}, {"shuo","uo"}, {"yo","yo"}},
  ["yj"] = {{"yao","yk"}, {"yan","yj"}, {"shan","uj"}, {"shao","uk"}},
  ["yl"] = {{"shai","ul"}},
  ["yp"] = {{"yun","yp"}, {"shun","up"}},
  ["yr"] = {{"yuan","yr"}, {"yue","yt"}, {"shuan","ur"}},
  ["ys"] = {{"yong","ys"}, {"shuang","ud"}},
  ["yv"] = {{"yu","yv"}, {"shui","uv"}},
  ["yw"] = {{"ye","ye"}, {"she","ue"}, {"shua","uw"}},
  ["yy"] = {{"yu","yu"}, {"shu","uu"}, {"ying","yy"}, {"shuai","uy"}},
  ["yz"] = {{"shei","uz"}},
  ["za"] = {{"za","za"}},
  ["zb"] = {{"zou","zb"}},
  ["zf"] = {{"zen","zf"}, {"zeng","zg"}},
  ["zh"] = {{"zang","zh"}},
  ["zi"] = {{"zi","zi"}, {"zuo","zo"}},
  ["zj"] = {{"zao","zk"}, {"zan","zj"}},
  ["zl"] = {{"zai","zl"}},
  ["zp"] = {{"zun","zp"}},
  ["zr"] = {{"zuan","zr"}},
  ["zs"] = {{"zong","zs"}},
  ["zv"] = {{"zui","zv"}},
  ["zw"] = {{"ze","ze"}},
  ["zy"] = {{"zu","zu"}},
  ["zz"] = {{"zei","zz"}},
}

local PINYIN_TO_ZRM26 = {
  ["a"] = "aa",
  ["ai"] = "ai",
  ["an"] = "aj",
  ["ang"] = "ah",
  ["ao"] = "ak",
  ["ba"] = "ba",
  ["bai"] = "bl",
  ["ban"] = "bj",
  ["bang"] = "bh",
  ["bao"] = "bk",
  ["bei"] = "bz",
  ["ben"] = "bf",
  ["beng"] = "bg",
  ["bi"] = "bi",
  ["bian"] = "bm",
  ["biao"] = "bc",
  ["bie"] = "bx",
  ["bin"] = "bn",
  ["bing"] = "by",
  ["bo"] = "bo",
  ["bu"] = "bu",
  ["ca"] = "ca",
  ["cai"] = "cl",
  ["can"] = "cj",
  ["cang"] = "ch",
  ["cao"] = "ck",
  ["ce"] = "ce",
  ["cen"] = "cf",
  ["ceng"] = "cg",
  ["cha"] = "ia",
  ["chai"] = "il",
  ["chan"] = "ij",
  ["chang"] = "ih",
  ["chao"] = "ik",
  ["che"] = "ie",
  ["chen"] = "if",
  ["cheng"] = "ig",
  ["chi"] = "ii",
  ["chong"] = "is",
  ["chou"] = "ib",
  ["chu"] = "iu",
  ["chua"] = "iw",
  ["chuai"] = "iy",
  ["chuan"] = "ir",
  ["chuang"] = "id",
  ["chui"] = "iv",
  ["chun"] = "ip",
  ["chuo"] = "io",
  ["ci"] = "ci",
  ["cong"] = "cs",
  ["cou"] = "cb",
  ["cu"] = "cu",
  ["cuan"] = "cr",
  ["cui"] = "cv",
  ["cun"] = "cp",
  ["cuo"] = "co",
  ["da"] = "da",
  ["dai"] = "dl",
  ["dan"] = "dj",
  ["dang"] = "dh",
  ["dao"] = "dk",
  ["de"] = "de",
  ["dei"] = "dz",
  ["den"] = "df",
  ["deng"] = "dg",
  ["di"] = "di",
  ["dia"] = "dw",
  ["dian"] = "dm",
  ["diao"] = "dc",
  ["die"] = "dx",
  ["ding"] = "dy",
  ["diu"] = "dq",
  ["dong"] = "ds",
  ["dou"] = "db",
  ["du"] = "du",
  ["duan"] = "dr",
  ["dui"] = "dv",
  ["dun"] = "dp",
  ["duo"] = "do",
  ["e"] = "ee",
  ["ei"] = "ei",
  ["en"] = "ef",
  ["eng"] = "eg",
  ["er"] = "er",
  ["fa"] = "fa",
  ["fan"] = "fj",
  ["fang"] = "fh",
  ["fei"] = "fz",
  ["fen"] = "ff",
  ["feng"] = "fg",
  ["fiao"] = "fc",
  ["fo"] = "fo",
  ["fou"] = "fb",
  ["fu"] = "fu",
  ["ga"] = "ga",
  ["gai"] = "gl",
  ["gan"] = "gj",
  ["gang"] = "gh",
  ["gao"] = "gk",
  ["ge"] = "ge",
  ["gei"] = "gz",
  ["gen"] = "gf",
  ["geng"] = "gg",
  ["gong"] = "gs",
  ["gou"] = "gb",
  ["gu"] = "gu",
  ["gua"] = "gw",
  ["guai"] = "gy",
  ["guan"] = "gr",
  ["guang"] = "gd",
  ["gui"] = "gv",
  ["gun"] = "gp",
  ["guo"] = "go",
  ["ha"] = "ha",
  ["hai"] = "hl",
  ["han"] = "hj",
  ["hang"] = "hh",
  ["hao"] = "hk",
  ["he"] = "he",
  ["hei"] = "hz",
  ["hen"] = "hf",
  ["heng"] = "hg",
  ["hong"] = "hs",
  ["hou"] = "hb",
  ["hu"] = "hu",
  ["hua"] = "hw",
  ["huai"] = "hy",
  ["huan"] = "hr",
  ["huang"] = "hd",
  ["hui"] = "hv",
  ["hun"] = "hp",
  ["huo"] = "ho",
  ["ji"] = "ji",
  ["jia"] = "jw",
  ["jian"] = "jm",
  ["jiang"] = "jd",
  ["jiao"] = "jc",
  ["jie"] = "jx",
  ["jin"] = "jn",
  ["jing"] = "jy",
  ["jiong"] = "js",
  ["jiu"] = "jq",
  ["ju"] = "ju",
  ["juan"] = "jr",
  ["jue"] = "jt",
  ["jun"] = "jp",
  ["ka"] = "ka",
  ["kai"] = "kl",
  ["kan"] = "kj",
  ["kang"] = "kh",
  ["kao"] = "kk",
  ["ke"] = "ke",
  ["kei"] = "kz",
  ["ken"] = "kf",
  ["keng"] = "kg",
  ["kong"] = "ks",
  ["kou"] = "kb",
  ["ku"] = "ku",
  ["kua"] = "kw",
  ["kuai"] = "ky",
  ["kuan"] = "kr",
  ["kuang"] = "kd",
  ["kui"] = "kv",
  ["kun"] = "kp",
  ["kuo"] = "ko",
  ["la"] = "la",
  ["lai"] = "ll",
  ["lan"] = "lj",
  ["lang"] = "lh",
  ["lao"] = "lk",
  ["le"] = "le",
  ["lei"] = "lz",
  ["leng"] = "lg",
  ["li"] = "li",
  ["lia"] = "lw",
  ["lian"] = "lm",
  ["liang"] = "ld",
  ["liao"] = "lc",
  ["lie"] = "lx",
  ["lin"] = "ln",
  ["ling"] = "ly",
  ["liu"] = "lq",
  ["lo"] = "lo",
  ["long"] = "ls",
  ["lou"] = "lb",
  ["lu"] = "lu",
  ["luan"] = "lr",
  ["lue"] = "lt",
  ["lun"] = "lp",
  ["luo"] = "lo",
  ["lv"] = "lv",
  ["ma"] = "ma",
  ["mai"] = "ml",
  ["man"] = "mj",
  ["mang"] = "mh",
  ["mao"] = "mk",
  ["me"] = "me",
  ["mei"] = "mz",
  ["men"] = "mf",
  ["meng"] = "mg",
  ["mi"] = "mi",
  ["mian"] = "mm",
  ["miao"] = "mc",
  ["mie"] = "mx",
  ["min"] = "mn",
  ["ming"] = "my",
  ["miu"] = "mq",
  ["mo"] = "mo",
  ["mou"] = "mb",
  ["mu"] = "mu",
  ["na"] = "na",
  ["nai"] = "nl",
  ["nan"] = "nj",
  ["nang"] = "nh",
  ["nao"] = "nk",
  ["ne"] = "ne",
  ["nei"] = "nz",
  ["nen"] = "nf",
  ["neng"] = "ng",
  ["ni"] = "ni",
  ["nian"] = "nm",
  ["niang"] = "nd",
  ["niao"] = "nc",
  ["nie"] = "nx",
  ["nin"] = "nn",
  ["ning"] = "ny",
  ["niu"] = "nq",
  ["nong"] = "ns",
  ["nou"] = "nb",
  ["nu"] = "nu",
  ["nuan"] = "nr",
  ["nue"] = "nt",
  ["nun"] = "np",
  ["nuo"] = "no",
  ["nv"] = "nv",
  ["o"] = "oo",
  ["ou"] = "ob",
  ["pa"] = "pa",
  ["pai"] = "pl",
  ["pan"] = "pj",
  ["pang"] = "ph",
  ["pao"] = "pk",
  ["pei"] = "pz",
  ["pen"] = "pf",
  ["peng"] = "pg",
  ["pi"] = "pi",
  ["pian"] = "pm",
  ["piao"] = "pc",
  ["pie"] = "px",
  ["pin"] = "pn",
  ["ping"] = "py",
  ["po"] = "po",
  ["pou"] = "pb",
  ["pu"] = "pu",
  ["qi"] = "qi",
  ["qia"] = "qw",
  ["qian"] = "qm",
  ["qiang"] = "qd",
  ["qiao"] = "qc",
  ["qie"] = "qx",
  ["qin"] = "qn",
  ["qing"] = "qy",
  ["qiong"] = "qs",
  ["qiu"] = "qq",
  ["qu"] = "qu",
  ["quan"] = "qr",
  ["que"] = "qt",
  ["qun"] = "qp",
  ["ran"] = "rj",
  ["rang"] = "rh",
  ["rao"] = "rk",
  ["re"] = "re",
  ["ren"] = "rf",
  ["reng"] = "rg",
  ["ri"] = "ri",
  ["rong"] = "rs",
  ["rou"] = "rb",
  ["ru"] = "ru",
  ["rua"] = "rw",
  ["ruan"] = "rr",
  ["rui"] = "rv",
  ["run"] = "rp",
  ["ruo"] = "ro",
  ["sa"] = "sa",
  ["sai"] = "sl",
  ["san"] = "sj",
  ["sang"] = "sh",
  ["sao"] = "sk",
  ["se"] = "se",
  ["sen"] = "sf",
  ["seng"] = "sg",
  ["sha"] = "ua",
  ["shai"] = "ul",
  ["shan"] = "uj",
  ["shang"] = "uh",
  ["shao"] = "uk",
  ["she"] = "ue",
  ["shei"] = "uz",
  ["shen"] = "uf",
  ["sheng"] = "ug",
  ["shi"] = "ui",
  ["shou"] = "ub",
  ["shu"] = "uu",
  ["shua"] = "uw",
  ["shuai"] = "uy",
  ["shuan"] = "ur",
  ["shuang"] = "ud",
  ["shui"] = "uv",
  ["shun"] = "up",
  ["shuo"] = "uo",
  ["si"] = "si",
  ["song"] = "ss",
  ["sou"] = "sb",
  ["su"] = "su",
  ["suan"] = "sr",
  ["sui"] = "sv",
  ["sun"] = "sp",
  ["suo"] = "so",
  ["ta"] = "ta",
  ["tai"] = "tl",
  ["tan"] = "tj",
  ["tang"] = "th",
  ["tao"] = "tk",
  ["te"] = "te",
  ["tei"] = "tz",
  ["teng"] = "tg",
  ["ti"] = "ti",
  ["tian"] = "tm",
  ["tiao"] = "tc",
  ["tie"] = "tx",
  ["ting"] = "ty",
  ["tong"] = "ts",
  ["tou"] = "tb",
  ["tu"] = "tu",
  ["tuan"] = "tr",
  ["tui"] = "tv",
  ["tun"] = "tp",
  ["tuo"] = "to",
  ["wa"] = "wa",
  ["wai"] = "wl",
  ["wan"] = "wj",
  ["wang"] = "wh",
  ["wei"] = "wz",
  ["wen"] = "wf",
  ["weng"] = "wg",
  ["wo"] = "wo",
  ["wu"] = "wu",
  ["xi"] = "xi",
  ["xia"] = "xw",
  ["xian"] = "xm",
  ["xiang"] = "xd",
  ["xiao"] = "xc",
  ["xie"] = "xx",
  ["xin"] = "xn",
  ["xing"] = "xy",
  ["xiong"] = "xs",
  ["xiu"] = "xq",
  ["xu"] = "xu",
  ["xuan"] = "xr",
  ["xue"] = "xt",
  ["xun"] = "xp",
  ["ya"] = "ya",
  ["yan"] = "yj",
  ["yang"] = "yh",
  ["yao"] = "yk",
  ["ye"] = "ye",
  ["yi"] = "yi",
  ["yin"] = "yn",
  ["ying"] = "yy",
  ["yo"] = "yo",
  ["yong"] = "ys",
  ["you"] = "yb",
  ["yu"] = "yu",
  ["yuan"] = "yr",
  ["yue"] = "yt",
  ["yun"] = "yp",
  ["za"] = "za",
  ["zai"] = "zl",
  ["zan"] = "zj",
  ["zang"] = "zh",
  ["zao"] = "zk",
  ["ze"] = "ze",
  ["zei"] = "zz",
  ["zen"] = "zf",
  ["zeng"] = "zg",
  ["zha"] = "va",
  ["zhai"] = "vl",
  ["zhan"] = "vj",
  ["zhang"] = "vh",
  ["zhao"] = "vk",
  ["zhe"] = "ve",
  ["zhei"] = "vz",
  ["zhen"] = "vf",
  ["zheng"] = "vg",
  ["zhi"] = "vi",
  ["zhong"] = "vs",
  ["zhou"] = "vb",
  ["zhu"] = "vu",
  ["zhua"] = "vw",
  ["zhuai"] = "vy",
  ["zhuan"] = "vr",
  ["zhuang"] = "vd",
  ["zhui"] = "vv",
  ["zhun"] = "vp",
  ["zhuo"] = "vo",
  ["zi"] = "zi",
  ["zong"] = "zs",
  ["zou"] = "zb",
  ["zu"] = "zu",
  ["zuan"] = "zr",
  ["zui"] = "zv",
  ["zun"] = "zp",
  ["zuo"] = "zo",
}


local FOLD_MAP = {
  e="w", t="r", u="y", o="i", d="s", g="f", k="j", c="x", n="b",
}

local function fold_17(s)
  return (s:gsub("[etuodgkcn]", FOLD_MAP))
end

-- 构建时填入共享键盘的另一个编码，两个编码共用一套按键，用 states 切换标签。
local ROW_ALIASES = {}

-- Module-level live Row 0 syllable keyboard sync state
local alt_layout = false
local last_emitted_kb = "zrm_17key"
local manual_target_idx = nil
local suppress_sync = false
local manual_bar_open = false
local combo_input, combo_start
local character_end
local candidate_offset = 0

-- 只有独立 APK 才打开原生横向选音栏。通知只含已确认的字节数和目标序号，
-- 不把原码、拼音或词句放入选项名。读音和锁定状态从同一帧的原码取得。
local native_strip = false
local last_span = ""
local function publish_span(ctx, start, target)
  if not native_strip then return end
  local span = "_zrm_span_" .. start .. "_" .. (target or 0)
  if span ~= last_span then
    last_span = span
    ctx:set_option(span, not ctx:get_option(span))
  end
end

local function parse_tokens(s)
  local tokens = {}
  local i = 1
  local n = #s
  while i <= n do
    local ch = s:sub(i, i)
    if ch == "'" then
      tokens[#tokens + 1] = { sep = true, raw = "'" }
      i = i + 1
    elseif i + 2 <= n and s:sub(i + 1, i + 1) == "_" and s:sub(i, i):match("%l") and s:sub(i + 2, i + 2):match("%l") then
      local a = s:sub(i, i)
      local b = s:sub(i + 2, i + 2)
      tokens[#tokens + 1] = { locked = true, zrm = a .. b, raw = a .. "_" .. b }
      i = i + 3
    elseif i + 1 <= n and s:sub(i, i):match("%l") and s:sub(i + 1, i + 1):match("%l") then
      local pair = s:sub(i, i + 1)
      tokens[#tokens + 1] = { locked = false, code17 = fold_17(pair), raw = pair }
      i = i + 2
    else
      tokens[#tokens + 1] = { single = true, raw = ch }
      i = i + 1
    end
  end
  return tokens
end

local function join_tokens(tokens)
  local parts = {}
  for i = 1, #tokens do
    parts[i] = tokens[i].raw
  end
  return table.concat(parts)
end

local function token_code17(tok)
  return tok.locked and fold_17(tok.zrm) or tok.code17
end

local function readings(tok)
  local code = tok and token_code17(tok)
  return code and ZRM17_SYLLABLES[code]
end

local function resolve_target_idx(tokens)
  if manual_target_idx and readings(tokens[manual_target_idx]) then
    return manual_target_idx
  end
  manual_target_idx = nil
  for i, tok in ipairs(tokens) do
    if not tok.locked and readings(tok) then
      return i
    end
  end
end

local function last_locked_idx(tokens)
  for i = #tokens, 1, -1 do
    if tokens[i].locked then
      return i
    end
  end
  return nil
end

local function get_unconfirmed_start(ctx)
  local comp = ctx.composition
  if not comp then
    return 0
  end
  local start_pos = 0
  local ok_segs, segs = pcall(function() return comp:toSegmentation() end)
  if ok_segs and segs then
    local ok_conf, conf_pos = pcall(function() return segs:get_confirmed_position() end)
    if ok_conf and type(conf_pos) == "number" and conf_pos > start_pos then
      start_pos = conf_pos
    end
  end
  local ok_back, back = pcall(function() return comp:back() end)
  if ok_back and back then
    local st = back.status
    if st == "kSelected" or st == "kConfirmed" then
      local cand_end = nil
      local ok_cand, cand = pcall(function() return ctx:get_selected_candidate() end)
      if ok_cand and cand then
        local ok_ce, ce = pcall(function() return cand._end end)
        if ok_ce and type(ce) == "number" then
          cand_end = ce
        end
      end
      if not cand_end then
        local ok_be, be = pcall(function() return back._end end)
        if ok_be and type(be) == "number" then
          cand_end = be
        end
      end
      if cand_end and cand_end > start_pos then
        start_pos = cand_end
      end
    elseif st == "kGuess" then
      local ok_bs, bs = pcall(function() return back.start end)
      if ok_bs and type(bs) == "number" and bs > start_pos then
        start_pos = bs
      end
    end
  end
  if start_pos > #ctx.input then
    return #ctx.input
  end
  return start_pos
end

local function rewrite_tail(ctx, unconfirmed_start, new_tail)
  suppress_sync = true
  local ok, err = pcall(function()
    if unconfirmed_start == 0 then
      ctx:clear()
      if #new_tail > 0 then
        ctx:push_input(new_tail)
      end
    else
      local tail_len = #ctx.input - unconfirmed_start
      if tail_len > 0 then
        ctx:pop_input(tail_len)
      end
      if #new_tail > 0 then
        ctx:push_input(new_tail)
      end
    end
  end)
  suppress_sync = false
  if not ok then
    error(err)
  end
end

local function emit_keyboard(ctx, kb_name, force)
  if force or kb_name ~= last_emitted_kb then
    last_emitted_kb = kb_name
    local opt = "_keyboard_" .. kb_name
    ctx:set_option(opt, not ctx:get_option(opt))
  end
end

-- _keyboard_* 会让同文移除整个 KeyboardView，另一指尚未抬起时就会收到
-- ACTION_CANCEL。连打期间只切换四个键的 states，并把读音放到分段提示里。
local function show_slots(ctx, opts)
  for i = 1, 4 do
    local name = "_zrm_slot_" .. i
    local enabled = opts ~= nil and i <= #opts
    if ctx:get_option(name) ~= enabled then
      ctx:set_option(name, enabled)
    end
  end
  local comp = ctx.composition
  if not comp or comp:empty() then return end
  local seg = comp:back()
  local prefix = "  〔"
  if seg.prompt ~= "" and seg.prompt:sub(1, #prefix) ~= prefix then return end
  if not opts then
    seg.prompt = ""
    return
  end
  local numbers = {"①", "②", "③", "④"}
  local parts = {}
  for i, opt in ipairs(opts) do
    parts[i] = numbers[i] .. opt[1]
  end
  seg.prompt = prefix .. table.concat(parts, " ") .. "〕"
end

local function sync_keyboard(ctx, force)
  if suppress_sync then return end
  local base_kb = alt_layout and "zrm_17key_alt" or "zrm_17key"
  if ctx:get_option("ascii_mode") or #ctx.input == 0 or not ctx:is_composing() then
    manual_target_idx, character_end, combo_input = nil, nil, nil
    manual_bar_open = false
    publish_span(ctx, 0, 0)
    show_slots(ctx, nil)
    emit_keyboard(ctx, base_kb, force)
    return
  end
  local start = get_unconfirmed_start(ctx)
  local tokens = parse_tokens(ctx.input:sub(start + 1))
  local idx = resolve_target_idx(tokens)
  local visible = ctx:get_option("auto_syl_bar") or manual_bar_open
  if native_strip and visible and not idx then idx = last_locked_idx(tokens) end
  publish_span(ctx, start, visible and idx)
  if idx and visible then
    show_slots(ctx, nil)
    local prefix = alt_layout and "w_" or "s_"
    local code = token_code17(tokens[idx])
    local alias = ROW_ALIASES[code]
    if ctx:get_option("_zrm_alt_row") ~= (alias ~= nil) then
      ctx:set_option("_zrm_alt_row", alias ~= nil)
    end
    emit_keyboard(ctx, prefix .. (alias or code), force)
  else
    manual_bar_open = false
    show_slots(ctx, readings(tokens[idx]))
    emit_keyboard(ctx, base_kb, force)
  end
end

local function navigate(ctx, tokens, step)
  local cur = resolve_target_idx(tokens) or (step > 0 and 0 or 1)
  for offset = 1, #tokens do
    local idx = (cur - 1 + step * offset) % #tokens + 1
    if readings(tokens[idx]) then
      manual_target_idx = idx
      manual_bar_open = true
      sync_keyboard(ctx, false)
      return
    end
  end
end

local function pick_character(ctx, start_pos, tokens)
  -- 仅限制本次候选词的范围，后面的原始编码留在 Rime 内，选字后自动续选。
  local pos = start_pos
  for _, tok in ipairs(tokens) do
    pos = pos + #tok.raw
    if not tok.sep then
      if not readings(tok) then return end
      manual_target_idx = nil
      manual_bar_open = true
      if pos < #ctx.input then
        character_end = pos
        ctx.caret_pos = pos
      end
      sync_keyboard(ctx, false)
      return
    end
  end
end

-- Keep the native Rime selection/space path, including Chinese fallback candidates.
-- The table is built lazily and bucketed by two folded keys. No 2^n expansion.
local by_pair, firsts
local function english(input, seg, env)
  local ctx = env.engine.context
  if not native_strip or not ctx:get_option("_zrm_english") or seg.start ~= 0
      or ctx:get_option("ascii_mode") or #input ~= #ctx.input or not input:match("^[a-z]+$") then return end
  if not by_pair then
    by_pair, firsts = {}, {}
    for code, word in require("zrm17_words"):gmatch("([a-z]+) ([a-zA-Z]+)") do
      local pair, initial = code:sub(1,2), code:sub(1,1)
      local bucket = by_pair[pair] or {}
      bucket[#bucket + 1] = {code, word}
      by_pair[pair] = bucket
      local short = firsts[initial] or {}
      if #short < 12 or #code == 1 then short[#short + 1] = {code, word} end
      firsts[initial] = short
    end
  end
  local more, n = {}, 0
  local function emit(word)
    local item = Candidate("zrm_en", seg.start, seg._end, word, "")
    item.quality = 1000 - n
    n = n + 1
    yield(item)
  end
  for _, entry in ipairs((#input == 1 and firsts[input] or by_pair[input:sub(1,2)]) or {}) do
    if entry[1] == input then
      emit(entry[2])
    elseif #more < 6 and entry[1]:sub(1, #input) == input then
      more[#more + 1] = entry[2]
    end
  end
  for _, word in ipairs(more) do
    if n >= 8 then break end
    emit(word)
  end
end

-- 只调整中文首屏，保留原 Candidate 对象的编码范围和用户词频学习。
local function candidates(input, env)
  local ctx = env.engine.context
  if native_strip and ctx:get_option("_zrm_english") then
    for cand in input:iter() do yield(cand) end
    return
  end
  local offset = candidate_offset
  local function offer(cand)
    if offset > 0 then
      offset = offset - 1
    else
      yield(cand)
    end
  end

  local pending, singles, others = {}, {}, {}
  local short, matched_short, prefix, wanted
  for cand in input:iter() do
    if #pending == 0 then
      local raw = ctx.input:sub(cand.start + 1, ctx.caret_pos)
      if not raw:match("^[a-z_']+$") or #raw:gsub("[_']", "") < 4 or utf8.len(cand.text) < 2 then
        offer(cand)
        break
      end
      prefix = cand.text:sub(1, (utf8.offset(cand.text, 3) or 1) - 1)
      local first = cand.text:sub(1, utf8.offset(cand.text, 2) - 1)
      local token = parse_tokens(raw)[1]
      wanted = {}
      local codes = " " .. (env.reverse:lookup(first) or "") .. " "
      for _, opt in ipairs(readings(token) or {}) do
        if (not token.locked or opt[2] == token.zrm) and codes:find(" " .. opt[1] .. " ", 1, true) then
          wanted[#wanted + 1] = " " .. opt[1] .. " "
        end
      end
    end
    pending[#pending + 1] = cand
    local index = #pending
    if index > 1 and cand.start == pending[1].start and cand._end < ctx.caret_pos and not cand.text:find("%a") then
      local n = utf8.len(cand.text)
      if n == 1 then
        local match = #wanted == 0
        if not match then
          local codes = " " .. (env.reverse:lookup(cand.text) or "") .. " "
          for _, py in ipairs(wanted) do
            if codes:find(py, 1, true) then match = true break end
          end
        end
        local pool = match and singles or others
        if #pool < 3 then pool[#pool + 1] = index end
      elseif n == 2 then
        short = short or index
        if cand.text == prefix then matched_short = index end
      end
    end
    if index >= 48 or (#singles == 3 and (matched_short or utf8.len(pending[1].text) == 2)) then break end
  end
  if #pending > 0 then
    local promoted = {[1] = true}
    offer(pending[1])
    short = matched_short or short
    if short then
      offer(pending[short])
      promoted[short] = true
    end
    for i = 1, 3 do
      local idx = singles[i] or others[i - #singles]
      if idx then
        offer(pending[idx])
        promoted[idx] = true
      end
    end
    for i, cand in ipairs(pending) do
      if not promoted[i] then offer(cand) end
    end
  end
  for cand in input:iter() do offer(cand) end
end

local function scroll_candidates(ctx, direction)
  if not ctx:has_menu() then return end
  local seg = ctx.composition:back()
  -- 短距离移动，窄屏上也能看到相邻候选。到末尾时保留最后一屏。
  local step = 3
  if direction > 0 then
    if not seg:get_candidate_at(step) then return end
    candidate_offset = candidate_offset + step
  else
    if candidate_offset == 0 then return end
    candidate_offset = math.max(0, candidate_offset - step)
  end
  ctx:refresh_non_confirmed_composition()
end

-- 仅在独立 APK 的万象方案中启用。Octagram 最长搭配 6 字，保留至多
-- 5 个前文汉字。只用 Rime 已经上屏的内容，不请求宿主输入框的文本。
local function prepare_context(ctx)
  local history = ctx.commit_history
  if ctx:get_option("_zrm_context_reset") then
    history:clear()
    ctx:set_option("_zrm_context_reset", false)
  end
  if not ctx:get_option("_zrm_context_allowed") then
    history:clear()
    return
  end
  if #ctx.input ~= 0 or history:empty() then return end
  local tail = ""
  local count = 0
  for _, entry in history:iter() do
    local text = entry.text
    local pos = #text + 1
    local boundary = false
    while pos > 1 and count < 5 do
      pos = utf8.offset(text, -1, pos)
      local c = utf8.codepoint(text, pos)
      if not ((c >= 0x4e00 and c <= 0x9fff) or (c >= 0x3400 and c <= 0x4dbf)) then
        boundary = true
        break
      end
      tail = utf8.char(c) .. tail
      count = count + 1
    end
    if count == 5 or entry.type == "zrm_context" or boundary or #text == 0 then break end
  end
  -- 用一次截断的上下文代替旧记录，保证前文不会重复拼接或跨越标点。
  if tail ~= history:latest_text() then
    history:clear()
    if tail ~= "" then history:push("zrm_context", tail) end
  end
end

local processor = {}

function processor.init(env)
  last_span = ""
  alt_layout = false
  last_emitted_kb = "zrm_17key"
  manual_target_idx = nil
  suppress_sync = false
  manual_bar_open = false
  combo_input, character_end = nil, nil
  candidate_offset = 0
  local ctx = env.engine.context
  env.with_context = native_strip and env.engine.schema.config:get_bool("translator/contextual_suggestions")
  if env.with_context then
    ctx.commit_history:clear()
    env.context_conn = ctx.option_update_notifier:connect(function(c, option)
      if option == "_zrm_context_reset" or option == "_zrm_context_allowed" or option == "ascii_mode" then
        c.commit_history:clear()
      end
    end)
  end
  env.update_conn = ctx.update_notifier:connect(function(c)
    if native_strip and #c.input == 0 and env.had_input and c:get_option("_zrm_english") then
      c:set_option("_zrm_english", false)
    end
    env.had_input = #c.input > 0
    sync_keyboard(c, false)
  end)
  env.select_conn = ctx.select_notifier:connect(function(c)
    candidate_offset = 0
    manual_target_idx, character_end, combo_input = nil, nil, nil
    manual_bar_open = true
    sync_keyboard(c, false)
  end)
  env.commit_conn = ctx.commit_notifier:connect(function(c)
    if native_strip and c:get_option("_zrm_english") then c:set_option("_zrm_english", false) end
    candidate_offset = 0
    manual_target_idx, character_end, combo_input = nil, nil, nil
    manual_bar_open = false
    sync_keyboard(c, false)
  end)
end

function processor.fini(env)
  if env.context_conn then
    env.context_conn:disconnect()
    env.context_conn = nil
  end
  if env.update_conn then
    env.update_conn:disconnect()
    env.update_conn = nil
  end
  if env.select_conn then
    env.select_conn:disconnect()
    env.select_conn = nil
  end
  if env.commit_conn then
    env.commit_conn:disconnect()
    env.commit_conn = nil
  end
end

function processor.func(key, env)
  if key:release() then
    return kNoop
  end
  local ctx = env.engine.context
  local repr = key:repr()
  if env.with_context then prepare_context(ctx) end

  if native_strip and repr == "Shift+F4" and not ctx:get_option("ascii_mode") then
    candidate_offset = 0
    ctx:set_option("_zrm_english", not ctx:get_option("_zrm_english"))
    if ctx:is_composing() then ctx:refresh_non_confirmed_composition() end
    return kAccepted
  end

  if repr == "Shift+F1" or repr == "Shift+F2" then
    scroll_candidates(ctx, repr == "Shift+F2" and 1 or -1)
    return kAccepted
  end
  candidate_offset = 0

  -- 同文仅在后按的键先松开时发送 combo。先让该键进入编码，即使另一个
  -- 触点被系统取消也不会丢字；待先按的键松开时，将其插回重叠段开头。
  local combo = repr:match("^Control%+Alt%+([a-z])$")
  if combo and not ctx:get_option("ascii_mode") and ctx.caret_pos == #ctx.input then
    local start = (combo_input == ctx.input) and combo_start or #ctx.input
    ctx:push_input(combo)
    combo_input, combo_start = ctx.input, start
    return kAccepted
  end
  if combo_input then
    local previous = combo_input
    combo_input = nil
    if repr:match("^[a-z]$") and previous == ctx.input and ctx.caret_pos == #previous then
      rewrite_tail(ctx, combo_start, repr .. previous:sub(combo_start + 1))
      sync_keyboard(ctx, false)
      return kAccepted
    end
  end

  if character_end then
    character_end = nil
    ctx.caret_pos = #ctx.input
    if repr == "BackSpace" or repr == "Shift+F3" then return kAccepted end
  end

  -- 原生栏点击是一次原子选音。序号来自这次按键临时设置的选项，
  -- 包括分隔符，已选汉字前缀不计入。无须用多次 F2 移动光标。
  local direct = native_strip and tonumber(repr:match("^Control%+F([5-8])$"))
  local slot = direct or tonumber(repr:match("^F([5-8])$"))
  if repr == "F1" or repr == "F2" or repr == "F3" or repr == "Shift+F3" or slot then
    if #ctx.input == 0 then return kAccepted end
    local start = get_unconfirmed_start(ctx)
    local tokens = parse_tokens(ctx.input:sub(start + 1))
    local idx = resolve_target_idx(tokens)
    if direct then
      idx = nil
      for i = 1, #tokens do
        if ctx:get_option("_zrm_pick_" .. i) then idx = i; break end
      end
      if not idx then return kNoop end
    end
    local opts = readings(tokens[idx])
    if slot then
      slot = slot - 4
      if opts and opts[slot] then
        local zrm = opts[slot][2]
        tokens[idx] = { locked = true, zrm = zrm, raw = zrm:sub(1, 1) .. "_" .. zrm:sub(2, 2) }
        manual_target_idx = nil
        manual_bar_open = true
        rewrite_tail(ctx, start, join_tokens(tokens))
        sync_keyboard(ctx, false)
        return kAccepted
      end
      if direct then return kAccepted end
      -- 对应 Slot_1..4 未使用时的「重选 / 选字 / 上音 / 下音」。
      repr = ({"F9", "Shift+F3", "F1", "F2"})[slot]
    end
    if repr == "F1" or repr == "F2" then
      navigate(ctx, tokens, repr == "F1" and -1 or 1)
      return kAccepted
    elseif repr == "F3" then
      manual_bar_open = true
      sync_keyboard(ctx, false)
      return kAccepted
    elseif repr == "Shift+F3" then
      pick_character(ctx, start, tokens)
      return kAccepted
    end
  end

  -- F9: 重选（解锁当前目标或最后一个已锁定音节，并切回该音节候选拼音栏）
  if repr == "F9" then
    if #ctx.input == 0 then
      return kAccepted
    end
    local unconfirmed_start = get_unconfirmed_start(ctx)
    local tail = ctx.input:sub(unconfirmed_start + 1)
    local tokens = parse_tokens(tail)
    local idx = (manual_target_idx and tokens[manual_target_idx] and tokens[manual_target_idx].locked)
      and manual_target_idx
      or last_locked_idx(tokens)
    if not idx then
      return kAccepted
    end
    local c17 = fold_17(tokens[idx].zrm)
    tokens[idx] = { locked = false, code17 = c17, raw = c17 }
    manual_target_idx = idx
    manual_bar_open = true
    rewrite_tail(ctx, unconfirmed_start, join_tokens(tokens))
    sync_keyboard(ctx, false)
    return kAccepted
  end

  -- F10/F11/F12: 双向切换居中数字区 ↔ 纯 6 列 17 键（竖屏: 6↔9，展开/横屏: 9↔6，利用单跳 landscape_keyboard）
  if repr == "F10" or repr == "F11" or repr == "F12" then
    alt_layout = not alt_layout
    sync_keyboard(ctx, true)
    return kAccepted
  end

  -- BackSpace: 优先撤销最近锁定音节或已选候选词，全部撤完才删末尾字母
  if repr == "BackSpace" then
    if #ctx.input == 0 then
      return kNoop
    end
    local unconfirmed_start = get_unconfirmed_start(ctx)
    local tail = ctx.input:sub(unconfirmed_start + 1)
    local tokens = parse_tokens(tail)
    local locked_i = last_locked_idx(tokens)
    if locked_i then
      local c17 = fold_17(tokens[locked_i].zrm)
      tokens[locked_i] = { locked = false, code17 = c17, raw = c17 }
      manual_target_idx = locked_i
      manual_bar_open = true
      rewrite_tail(ctx, unconfirmed_start, join_tokens(tokens))
      sync_keyboard(ctx, false)
      return kAccepted
    end
    if unconfirmed_start > 0 then
      local ok_reopen, reopened = pcall(function() return ctx:reopen_previous_segment() end)
      if ok_reopen and reopened then
        manual_target_idx = nil
        sync_keyboard(ctx, false)
        return kAccepted
      end
    end
    return kNoop
  end

  -- 清空时连同已确认的分段一起清掉。默认 Escape 只会撤回最后一段。
  if repr == "Shift+F9" or repr == "Escape" then
    if #ctx.input == 0 then return repr == "Shift+F9" and kAccepted or kNoop end
    manual_target_idx, character_end, combo_input = nil, nil, nil
    manual_bar_open = false
    ctx:clear()
    sync_keyboard(ctx, false)
    return kAccepted
  end

  return kNoop
end

return {
  english = { func = english },
  processor = processor,
  candidates = {
    init = function(env) env.reverse = ReverseLookup("my_rime_ice") end,
    func = candidates,
  },
}
