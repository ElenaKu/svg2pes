"""
Thread brands: match the design colours to real threads you can buy.

    --threads design             exact design colours, as before (default)
    --threads madeira-polyneon   Madeira Polyneon 40 (polyester)
    --threads madeira-rayon      Madeira Classic Rayon 40
    --threads floriani           Floriani Polyester

With a brand, every thread colour of the PES is replaced by the nearest colour of
that brand's card (CIEDE2000 colour difference in CIELAB), and the PES thread list
gets the brand, the colour number and its name. Embroidery software (PE-Design,
Embrilliance, Ink/Stitch, ...) shows them; the machine itself may still show the
nearest colour of its own (Brother) thread chart. The converter also prints the
list of threads to buy.

The colour values are screen approximations of the shade cards, taken from the
thread palettes of the Ink/Stitch project (github.com/inkstitch/inkstitch, GPL-3.0).
Always check a real shade card before buying: screens differ.
"""
import numpy as np

import common

BRANDS = {
    # key: (label in lists, PES "brand" field, PES "chart" field)
    'madeira-polyneon': ('Madeira Polyneon 40', 'Madeira', 'Polyneon 40'),
    'madeira-rayon': ('Madeira Classic Rayon 40', 'Madeira', 'Classic Rayon 40'),
    'floriani': ('Floriani Polyester', 'Floriani', 'Polyester'),
}
CHOICES = ['design'] + list(BRANDS)
_cache = {}


def add_arguments(ap):
    ap.add_argument('--threads', choices=CHOICES, default='design',
                    help='thread brand: design = exact design colours (default); otherwise every colour is '
                         'replaced by the nearest thread of Madeira Polyneon, Madeira Classic Rayon or '
                         'Floriani Polyester, with its number and name in the PES')


def palette(brand):
    """[(number, name, (r, g, b))] of a brand's colour card"""
    if brand not in _cache:
        rows = []
        for line in _DATA[brand].strip().splitlines():
            num, hx, name = line.split(' ', 2)
            rows.append((num, name, (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))))
        lab = rgb_to_lab(np.array([r[2] for r in rows], float))
        _cache[brand] = (rows, lab)
    return _cache[brand][0]


def rgb_to_lab(rgb):
    """sRGB 0..255 (..., 3) -> CIELAB (D65)"""
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def delta_e2000(lab1, lab2):
    """CIEDE2000 difference between lab1 (3,) and every row of lab2 (n, 3)"""
    L1, a1, b1 = lab1
    L2, a2, b2 = lab2[:, 0], lab2[:, 1], lab2[:, 2]
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cm = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cm ** 7 / (Cm ** 7 + 25.0 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp = L2 - L1
    dCp = C2p - C1p
    dh = h2p - h1p
    dh = np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh))
    dh = np.where(C1p * C2p == 0, 0, dh)
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh / 2))
    Lpm = (L1 + L2) / 2
    Cpm = (C1p + C2p) / 2
    hs = h1p + h2p
    hpm = np.where(C1p * C2p == 0, hs,
                   np.where(np.abs(h1p - h2p) <= 180, hs / 2, np.where(hs < 360, (hs + 360) / 2, (hs - 360) / 2)))
    T = (1 - 0.17 * np.cos(np.radians(hpm - 30)) + 0.24 * np.cos(np.radians(2 * hpm))
         + 0.32 * np.cos(np.radians(3 * hpm + 6)) - 0.20 * np.cos(np.radians(4 * hpm - 63)))
    dtheta = 30 * np.exp(-(((hpm - 275) / 25) ** 2))
    Rc = 2 * np.sqrt(Cpm ** 7 / (Cpm ** 7 + 25.0 ** 7))
    Sl = 1 + 0.015 * (Lpm - 50) ** 2 / np.sqrt(20 + (Lpm - 50) ** 2)
    Sc = 1 + 0.045 * Cpm
    Sh = 1 + 0.015 * Cpm * T
    Rt = -np.sin(np.radians(2 * dtheta)) * Rc
    return np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def nearest(brand, rgb):
    """the brand's thread closest to rgb: (number, name, (r, g, b), delta_e)"""
    palette(brand)
    rows, lab = _cache[brand]
    d = delta_e2000(rgb_to_lab(np.array(rgb, float)), lab)
    i = int(np.argmin(d))
    return rows[i] + (float(d[i]),)


def _rgb(color):
    return ((color >> 16) & 255, (color >> 8) & 255, color & 255)


def apply(pattern, brand):
    """Set the brand thread on every thread of a pyembroidery pattern (in place).
    Returns the thread list, one entry per colour block in sewing order:
    [dict(n, design, hex, brand, number, name, delta_e)]; with brand 'design' only
    the design colours (number and brand empty)."""
    out = []
    for i, th in enumerate(pattern.threadlist):
        rgb = _rgb(th.color)
        if brand in (None, '', 'design'):
            out.append(dict(n=i + 1, design=common.hex_color(rgb), hex=common.hex_color(rgb), brand='', number='',
                            name=th.description or '', delta_e=0.0))
            continue
        label, pes_brand, chart = BRANDS[brand]
        # the design colour stays the matching key: re-applying gives the same thread
        design = getattr(th, 'design_hex', None) or common.hex_color(rgb)
        num, name, trgb, de = nearest(brand, tuple(int(design[k:k + 2], 16) for k in (1, 3, 5)))
        th.color = (trgb[0] << 16) | (trgb[1] << 8) | trgb[2]
        th.catalog_number = num
        th.description = name
        th.brand = pes_brand
        th.chart = chart
        th.design_hex = design
        out.append(dict(n=i + 1, design=design, hex=common.hex_color(trgb), brand=label, number=num, name=name,
                        delta_e=round(de, 1)))
    return out


def shopping_list(threads):
    """distinct threads of a thread list, in order of first use: [dict(brand, number, name, hex, blocks)]"""
    seen = {}
    for t in threads:
        key = (t['brand'], t['number'] or t['hex'])
        if key not in seen:
            seen[key] = dict(brand=t['brand'], number=t['number'], name=t['name'], hex=t['hex'], blocks=[])
        seen[key]['blocks'].append(t['n'])
    return list(seen.values())


def describe(threads):
    """text lines of the thread list (CLI output and the hooping plan)"""
    if not threads or not threads[0]['brand']:
        return []
    lines = [f"threads ({threads[0]['brand']}), in sewing order:"]
    for t in threads:
        lines.append(f"  {t['n']:2d}. {t['brand']} {t['number']} {t['name']}  {t['hex']}"
                     f"  (design {t['design']}, difference {t['delta_e']:g})")
    buy = shopping_list(threads)
    lines.append(f"to buy: {len(buy)} spool(s): " + ', '.join(f"{b['number']} {b['name']}" for b in buy))
    return lines


# number, colour (sRGB hex), name; one thread per line
_DATA = {
    'madeira-polyneon': '''
1610 B7C3C5 Celestial Blue
1611 9EA9B1 Highrise
1612 97A6B4 Blue Fog
1613 939E9E Platinum
1614 636767 Medium Grey
1615 707676 Metal
1616 E17274 Shell Pink
1617 5A5660 Gray Ridge
1618 71737E Silver Rose
1619 63656C Gray Ridge
1620 FC8C97 Azalea
1621 C4562D Old Dark Tex Orange
1622 EEDFBC Tusk
1623 F5E154 Copper
1624 F4A731 Gold
1625 C37F29 Copper
1626 F8C578 Sunset Gold
1627 79758B Purple Ash
1628 7EA8C0 Pale Purple
1629 C2C7DA Paris Blue
1630 9491BA Violet Tulip
1631 8D679D Laurie Lilac
1632 40354F Fleet Blue
1633 5D2A65 Dark Purple
1634 40345A Purple Accent
1635 6C2F41 Dark Maroon
1637 BC2130 Warm Red
1638 852D32 Cherry Jubilee
1639 AD3E41 Red Berry
1640 5E6162 Twilight
1641 35393D Black
1642 295A94 Blue
1643 2D3541 Navy
1645 77C7BB Seafrost
1647 88BA9C Cameo Green
1648 899B63 Sage Green
1649 74952B Meadow
1650 367936 Medium Green
1651 008445 Kelly
1652 3B797A Deep Atlantic
1653 F0BCA9 Peach
1654 664F4C Twilight Mauve
1656 BF9A88 Light Red / Orange
1657 875B43 Light Cocoa
1658 794639 Brown
1659 523834 Dark Oak
1660 B1A4A0 Light Brown
1661 F1EBCA Celery
1662 8B8476 Atmosphere
1663 6E6355 Cinder
1664 615D56 Black Chrome
1665 494943 Charcoal Gray
1666 F4E5B3 Wheat
1668 64766A Water Lilly
1669 414C42 Dark Army Green
1670 D5A768 Old Gold
1671 5B85A2 Slate Blue
1672 A7793E Shimmering Gold
1673 AD8E5E Beige
1674 8DBCDC Angel Falls
1675 7AAED5 Caribbean Blue
1676 2E4B86 Royal
1677 004D51 Deep Windsor
1678 ED552E Fluorescent Orange
1680 5C3C5B Port Wine
1681 BD3755 Atom Red
1682 CDBFAC Taupe
1683 FFC556 Buttercup
1684 BEA273 Warm Sand
1685 008681 J. Turquoise
1686 D2D3D2 Gray Lilac
1687 BDC5C3 Vapor
1689 6C6E6C Gull
1690 174C4B Dark Blue
1692 9EC7C3 Pale Blue
1694 00A0AE Marine Aqua
1695 0089A3 Dark Blue
1701 489F30 Absinthe Green
1702 68BA84 Meadow
1703 0A5D42 Dark Green
1704 1A4A3F Evergreen
1705 373D32 Dark Army
1706 948949 Cypress
1707 C54A5B Dusky Rose
1709 CE3893 Passion
1710 963071 Dark Red
1711 A18CB1 Wisteria
1712 AA7AA6 Smoky Grape
1713 F4CBCD Petal Pink
1718 919BA2 Highrise
1719 6E3E65 Plum Wine
1720 6C385B Dark Purple
1721 EB6492 Begonia
1722 43377B Purple Maze
1723 F6D1A8 Impala
1724 DEAD39 Pollen Gold
1725 CA8C3F Old Gold
1726 B5805A Sirocco
1727 EDD475 Mimosa
1728 98806A Fawn
1729 967B6C Fawn
1730 7D5C39 Sand Dune
1731 9E7D92 Very Grape
1733 3B7BB0 Violet
1734 E43546 Desert Rose
1735 F2D262 Lemon
1736 91857A Medium Green / Yellow
1738 C5B79C Pistachio
1739 4E4A4A Dark Grey
1740 7B787D Silver Rose
1741 747573 Gull
1742 223D5C Blue Ribbon
1743 2F375C Light Navy
1744 68574C Egyptian Brown
1745 765D53 Fungi
1746 28A39D Nile Blue
1747 A41E35 Very Red
1748 A9DD76 Spruce
1749 37A346 Medium Green
1750 00714A Dark Green
1751 007C49 Vibrant Green
1752 F8AC88 Coral Reef
1753 B86B45 Date
1754 D83A4A Spanish Red
1755 F78F47 Marigold
1756 5B5A2F Green
1757 63522F Dark Green / Yellow
1758 6E4A35 Dark Brown
1759 967D39 Foliage Green
1760 4A707F Medium Green / Blue
1761 88A6B4 Stone Blue
1762 135368 Deep Windsor
1763 DD7B2A Karat
1764 2C485D Blue Ribbon
1765 ED701F Pumpkin
1766 353B1A Violet Blue
1767 263D76 Royal
1768 A9B882 Celadon Green
1769 5C772C Pale Green
1770 46713E Green
1771 E0A242 Gold
1772 D89625 Old Gold
1773 B06632 Almond
1775 3F7B9D Lake Blue
1776 1C4E68 Blue
1777 EF877E Coral
1778 E75F3E Orange
1779 E23E28 Honeysuckle
1780 006852 Green Forest
1781 991E3A Burgundy
1782 853448 Red Jubilee
1783 852C58 Red Licorice
1784 752C3A Wine
1785 682B44 Grape Shake
1786 B02E54 Candy Apple Red
1787 B5326C Cherrystone
1788 773269 Dark Purple
1789 643E58 Medium Purple
1790 7E6F31 Palmetto
1791 AF7940 Earthen Tan
1792 B28836 Autumn Green
1793 75602F Sand Dune
1794 564D30 Dark Olive Green
1795 494735 D. H. Green
1796 5F572F Khaki
1797 00699B Solar Blue
1798 3F4034 Charcoal Gray
1799 00B09E M. D. Green
1800 2F3032 Black
1801 E4E8FF Barely Blue
1802 ECEDFF Aspen White
1803 EDECDF Lily White
1804 ECECE6 Blanc de Blanc
1805 DDE1FF Lilac Hint
1809 B6A155 Hemp
1810 ADB0AE Pale Grey
1811 A9B0B1 Traditional Gray
1812 A9AAA4 Vapor Blue
1815 FCBED2 Pink
1816 FDAFC0 Dusty Rose
1817 F6A696 Flamingo
1818 E4BDB9 Crystal Pink
1819 FB9F9D Shell Pink
1820 F59482 Flamingo
1821 A43B34 Red Bittersweet
1822 E2DCC5 Seashell
1823 F9FF00 Yellow
1824 FFDD00 Canary
1825 F9B200 Gold
1826 FFC67C Honey
1827 55B9D6 Medium Blue
1828 418BAE Pale Purple
1829 0066A0 Fire Blue
1830 6586BC Jay Blue
1831 9A649C Medium Purple
1832 6A5595 Purple Shadow
1833 772D73 Dark Purple
1834 967AA2 Iris
1835 863149 Perfect Ruby
1836 4C3738 Brown Stone
1837 FF3E26 Fluo Pink
1838 B42232 Foxy Red
1839 AD1D31 Lipstick
1840 747D87 Wild Dove
1841 4F565C Midnight
1842 005595 Fire Blue
1843 0F4678 Royal Blue
1844 31333E Smokey
1845 6DC39F Neptune Green
1846 009290 J. Turquoise
1847 42AB92 Isle Green
1848 759F56 Meadow
1849 217B68 Green Bay
1850 5CCA4B Green
1851 005E38 Fleece Green
1852 327C92 Faded Denim
1853 EFBC9A Bamboo
1854 9C8480 Twilight Mauve
1855 B39371 Wicker
1856 9F5539 Chocolate
1857 895235 Mushroom
1858 653730 Mink Brown
1859 4B3F3E Brown Mule
1860 B0A697 String
1861 F0CB7B Cornsilk
1862 948F83 Vertiver Green
1863 DBD2B1 Cocoa Mulch
1866 F0DD91 Pale Yellow
1867 E4FF82 Applegreen
1868 00936D Jungle Green
1869 DD883A Golden Earth
1870 EBA66D Chamois
1871 78ACC8 Sky Blue
1872 635142 Antler
1874 90B3D8 Baby Blue
1878 C82F2B Saffron
1879 007865 Green Forest
1880 783F84 Dark Purple
1882 F9C5AD Tawny
1883 FFF900 Canary
1884 C5A98D Rattan
1885 A07E61 Tawny Birch
1886 BFB9BA Stainless Steel
1887 462F39 Shark
1888 00A1A3 Marine Blue
1890 007C80 Mallard Blue
1891 005561 Deep Windsor
1892 78C8CC Turquoise
1893 2EADC9 Surf Blue
1895 0094AA Dark Aqua Green
1896 007088 Dark Blue
1898 9D4B38 Desert Sand
1899 873B31 Red Bittersweet
1900 9ABA9B Nile
1901 60AB27 Emerald
1902 2D4A38 Mitchell Green
1903 3A594E Evergreen
1904 475B4A Chinois Green
1905 3B4A37 Mitchell Green
1906 6A563F Dark Olive Green
1907 FF3D67 Fluorescent Red
1908 FF4368 Dark Fluo Pink
1909 FF6790 Dark Pink
1910 D6245E Strawberry
1911 CBADCF Light Pink
1915 FDAFB7 Emily Pink
1917 CB7387 Rapture Rose
1918 8A8B8E Limestone
1919 A05566 Maroon
1920 CEC489 Cocoon
1921 F393B8 Wild Pink
1922 4D3275 Purple Accent
1923 FFBB54 Merit Gold
1924 FBD400 Moonbeam
1925 FFD82B Merit Gold
1926 AE846C Tawny Birch
1927 DCB192 Gold
1928 8D7765 Moon Rock
1929 695B53 Best Brown
1930 4A5191 Violet Blue
1931 403A3C Dark Grey
1932 7CC5DC Pale Blue
1933 7980AF Light Purple
1934 005D99 Light Blue / Green
1935 E8FF00 Lemon
1936 7D6F62 Dark Grey
1937 FFAB00 Orange
1938 B9A999 Mushroom
1939 A08A60 Nouget
1940 CCCB4C Fluo Orange
1941 BC8B8F Light Pink
1942 8F5653 Brown
1943 5B70AC Violet
1944 2E3C4A Blue Ribbon
1945 724F46 Brown
1946 FF6115 Neon Orange
1947 FF4943 Red
1948 FD8BA5 Azalea
1949 F0E7D4 Moonbeam
1950 76D638 Green
1951 F6992A Honeydew
1952 FB7B62 Coral
1953 A2C4DC Sky Blue
1954 FF4951 Bitteroot
1955 F38B1C Honeydew
1956 8B8055 Olive Green
1957 4A4032 Best Brown
1958 70494A Coffee Bean
1959 A78915 Shimmering Gold
1960 738C9E Country Blue
1961 4F6D83 Tempest
1962 254553 Dark Blue
1963 4B576D Purple Sage
1964 485B72 Ash
1965 F96722 Orange
1966 293451 Light Navy
1967 233957 Light Navy
1968 6B9659 Fair Green
1969 6C6C58 Hedge
1970 345C3E Evergreen
1971 F9B324 Manila
1972 FFBB00 Merit Gold
1973 935D34 Chocolate
1974 8A3F40 Burgundy
1975 285578 Blue
1976 2C3646 Cadet
1977 0081AF Dark Turquoise Blue
1978 FF8442 Orange
1979 005F43 Frosty Spruce
1980 FBC11A Manila
1981 872A39 Wine
1982 7F2531 Burgundy
1983 4E3443 Plum
1984 B52962 Ruby Glint
1985 005B4F Green
1986 AB2245 Candy Apple Red
1987 E43C22 Fluorescent Orange
1988 008C43 Kelly
1989 009A67 Irish Green
1990 D85F95 Ruby Glint
1991 007379 Blue / Green
1992 005F76 Peacock
1993 D7315C Cerise
1994 EB4D70 Bashful Pink
1995 FFFF00 Bright yellow
1996 2A4240 Green Sail
1997 3B303D Black
1998 7E6064 Elderberry
1999 663131 Dark Brown
''',
    'madeira-rayon': '''
1000 28292A Black
1001 E3E5FB Bright White
1002 E7E7F4 Bright White
1003 E9E7E7 Natural White
1004 EAE8EE Blue Blush
1005 E0E4FF Billowing Sail
1006 29282A Diamond Black
1007 2A2829 Black
1008 282A2C Ruby Black
1009 2B2B30 Sapphire Black
1010 C2C4BF Vapor
1011 A9AFB2 Traditional Gray
1012 A3AFB3 Whisper Grey
1013 EED1CA Rosewater
1014 EEB2BC Orchid Pink
1015 E9B3B1 Desert Bloom
1016 EA9595 Emily Pink
1017 F4BCAC Peach
1018 F0B4A8 Flesh Pink
1019 E9ACA5 Flesh Pink
1020 F7887D Flamingo
1021 BA522F Old Dark Tex Orange
1022 EAE3B9 Medium Yellow
1023 F3DA68 Lemon
1024 FFA617 Buttercup
1025 CD8126 Pollen Gold
1026 F4BC8B Glow
1027 9ABACA Cadet Blue
1028 5A89AA Caribbean Blue
1029 2E89BD Dolphin Blue
1030 94A9C2 Lake Blue
1031 C7A1BF Carnatio
1032 816C9D Iris
1033 6E4981 Mulberry
1034 994262 Burgundy
1035 632F3D Warm Wine
1036 593032 Dark Sepia
1037 BE1422 Tuxedo Red
1038 8C2F33 Red Bittersweet
1039 A12831 Red Berry
1040 8A8689 Silvery Gray
1041 6E747B Metal
1042 214F77 Imperial Blue
1043 2C3445 Black
1044 2E313E Navy
1045 86CCBF Seafrost
1046 4FAC98 Pale Green
1047 9EBDA2 Mint
1048 7B9553 Green Dust
1049 6FA04D Spruce
1050 459645 Emerald
1051 008745 Kelly
1052 397474 Imperial Aqua
1053 E7B7A5 Peach
1054 AC837A Tawny Birch
1055 D4B18F Cream
1056 9E6947 Wicker
1057 A07155 Fawn
1058 71463B Mushroom
1059 423734 Egyptian Brown
1060 B3A697 Platinum
1061 F4DAAB Wheat
1062 8D867A Pale Grey
1063 7C7669 Medium Green / Yellow
1064 FFC71D Daffodil
1065 E57821 Mango
1066 F5D6A1 Pale Yellow
1067 F0DDA6 Sunshine
1068 FFBC16 Canary
1069 FFB104 Manila
1070 D2A970 Yellow Gold
1071 E9E5DC Natural White
1072 DCD2BD Aspen White
1073 CCDBCF Billowing Sail
1074 95B5CF Ice Blue
1075 84A8C8 Baby Blue
1076 005796 Blue
1077 E2433D Paprika
1078 ED532A Paprika
1079 00874F Kelly
1080 A67DA9 Medium Pink
1081 BA3051 Wildfire
1082 CDBAA6 Ivory
1083 FACE5A Moonbeam
1084 D2B99D Sea Mist
1085 B8B5AF White Sand
1086 C7C9C6 Palest Ivory
1087 BCBCB8 Pearl Gray
1088 61A9AC Aquamarine
1089 6CA9B2 Basic Turquoise
1090 148589 M. D. Green
1091 007080 Dark Aqua Green
1092 93C2D1 Cadet Blue
1093 1BBBC9 Indian Ocean Blue
1094 00B3C9 Periwinkle
1095 00A9C2 Aquamarine
1096 007D9B Pretty Blue
1097 AFD2C0 Bleached Aqua
1098 588773 Blue Surf
1099 BAC19F Pastel Green
1100 BED1B2 Pastel Green
1101 488F52 Emerald
1102 B6AF7C Green Haze
1103 344D3B Holly
1104 C1C596 Lime Cream
1105 ABA37E Silver Fern
1106 978C54 Crescent Moon
1107 E86276 Shell Pink
1108 E98BA3 Dusty Rose
1109 CF4D88 Ruby Glint
1110 BF2F6E Ruby Glint
1111 C5ADC5 Light Pink
1112 534680 Purple Accent
1113 EBC5C0 Pink Mist
1114 EABABA Bisque
1115 EFBBC1 Crystal Pink
1116 EBADBF Orchid Pink
1117 D4628E Begonia
1118 899193 Banner Gray
1119 9C4F64 K. A. Bronze
1120 E6BAC9 Crystal Pink
1121 E2AFC5 Pink
1122 4E3568 Purple Shadow
1123 EDE0BF Tusk
1124 FAC74B Star Gold
1125 F1B13C Manila
1126 AE7D5A Light Bronze
1127 DCBAA5 Alesan
1128 A29082 Taupe
1129 483933 Egyptian Brown
1130 493937 Espresso
1131 3B3431 Dark Grey
1132 88BBCF Pale Blue
1133 277EB7 Dolphin Blue
1134 005592 Fire Blue
1135 F5D777 Lemon
1136 8B796C String
1137 F48C0D Merit Gold
1138 CCBAA4 Seashell
1140 808033 Tamarack
1141 9C7178 Light Pink
1142 B79B8F Whisper Pink
1143 4B6B99 Jay Blue
1144 846A57 Light Cocoa
1145 5E3E35 Brown
1146 D42727 Saffron
1147 B60F2F Foxy Red
1148 DC8B9A Medium Pink
1149 DCC7B3 Ecru
1150 DBE08C Pebblestone
1151 BBC5CE Silver Moon
1152 FA8972 Arctic Ice
1153 ACBFCB Illusion Blue
1154 D84660 Cerise
1155 F59E65 Chamois
1156 787346 Medium Green / Yellow
1157 776B4C Desert Cactus
1158 794337 Mushroom
1159 D2A142 Black Eyed Susie
1160 4C7283 Wonder Blue
1161 2D4851 Deep Windsor
1162 1F3F4A Deep Windsor
1163 80979E Blue Gray
1164 535A63 Gull
1166 1E4482 Royal
1167 234877 Blue Suede
1168 96A84E Sharp Green
1169 8D9949 Medium Green
1170 5A6E29 Meadow
1171 F0AF45 Star Gold
1172 E7982D Buttercup
1173 C2793F Almond
1174 843A37 Burgundy
1175 3B688D Slate Blue
1176 0081B6 Baltic Blue
1177 006DA7 Ocean Blue
1178 F66943 Orange
1179 C9524B Dark Rust
1180 E6C44A Daffodil
1181 892533 Red Berry
1182 782B3C Burgundy
1183 8D3152 Cranberry
1184 BD1D44 Wildfire
1185 00625E Imperial Aqua
1186 A90042 Red
1187 B71855 Dark Pink
1188 7A3B6D Dark Red
1189 3F5435 Holly
1190 957F3D Medium Yellow / Green
1191 927038 Autumn Green
1192 A9792A Bullion
1193 B49F55 Hemp
1194 715C2D Desert Cactus
1195 8FC3B4 Pale Green
1196 A1822A Black Eyed Susie
1198 B5C6D6 Cadet Blue
1199 2A2E36 Black
1212 A3AFB3 Pale Silver
1217 EFB296 Opaline
1218 AD726B Mahogany Rose
1219 A3BCB8 Sprite
1220 E17578 Pink Icing
1221 AA4134 Dark Rust
1222 E9DEBA Celery
1223 EFC82C Canary
1224 E2BC51 Star Gold
1225 C98D47 Pollen Gold
1226 D58D64 Buff Orange
1227 799C97 Pale Blue
1228 6D6258 Vertiver Green
1229 5D5147 Dark Grey
1230 614E3F Fungi
1232 A799BB Violet
1233 4E4564 Blackberry
1234 BE3763 Dark Pink
1235 9A688E Rose Dust
1236 4E2A36 Plum
1238 812833 Dark Orange / Red
1239 575251 Twilight
1240 726967 Charcoal
1241 3B3F45 Black
1242 233D5B Blue Ink
1243 333C53 Light Navy
1244 2D3038 Black
1245 2B9F84 Seafoam
1246 008B87 M. D. Green
1247 00936D Peppermint
1248 9ACE69 Sharp Green
1249 0EA146 Harvest Green
1250 007047 Dark Green
1251 00914C Vibrant Green
1252 375B63 Deep Atlantic
1253 CD7A4E Toast
1254 E38D81 Flamingo
1255 C1956C Gold
1256 AF7F56 Sirocco
1257 9C562F Orange / Brown
1258 7E4833 Light Cocoa
1259 775854 Dark Brown
1260 C0B085 Wheat
1261 939DC3 Pastel Lilac
1263 7E7897 Sterling
1264 938C9E Thistle
1266 2B5392 Jamie Blue
1267 ECE2AB PaleYellow
1270 E4BA82 Glow
1272 DBA272 Impala
1273 A78C61 Candied Ginger
1274 70A8C6 Sky Blue
1275 7991B7 Cosmic Sky
1276 407497 Pale Purple
1277 273C52 Blue
1278 FF6616 Pumpkin
1279 008173 Peppermint
1280 007763 Jade
1281 9F233F Atom Red
1282 6AC6A3 Pale Aqua
1284 006253 Green Forest
1286 CFCDCA Dawn Blue
1287 6B6869 Metal
1288 7A7976 Moon Mist
1289 4698A5 Capri
1290 154B4B Blue Spruce
1291 006473 Mallard Blue
1292 8EC4C3 Light Blue
1293 006D70 M. D. Green
1294 00819B Blue / Green
1295 008CAC Dark Blue / Green
1296 005F7E Peacock
1297 0071A3 Baltic Blue
1298 00867A Brite Jade
1299 00B9AC Aqua Pearl
1301 38A87D Bluestone
1302 7ACE96 Pale Aqua
1303 364033 Dark Army Green
1304 0E4E3F Dark Green
1305 C1B597 Light Green / Yellow
1306 7B7966 Arcadian Green
1307 DA4751 Scarlet
1308 6B6D59 Medium Green / Yellow
1309 D66399 Wild Pink
1310 953C73 Hot Peony
1311 8E8BB8 Pale Purple
1312 58496F Purple Accent
1313 443555 Purple Accent
1315 E49CA7 Pink Mist
1317 E9A09B Emily Pink
1318 424047 Dark Grey
1319 A26689 Hot Pink
1320 5A405C Medium Purple
1321 E192B8 Petal Pink
1322 413F79 Dark Purple / Navy
1323 CDAF4C Yellow
1328 987D6E Shadow Gray
1329 7C6054 Dark Olive Green
1330 515E97 Violet
1334 613267 Mulberry
1335 4565A2 Violet
1336 6E5851 Dark Brown
1337 999A87 Pussywillow Gray
1338 AB8F6A Olive Drab
1339 A7A595 Pale Gray Green
1340 8D8430 Crescent Moon
1341 A46462 K. A. Bronze
1342 C19988 Amber Beige
1343 353862 Blue Ink
1344 8F7154 Beige
1347 765B34 Earthen Tan
1348 795D3C Earthen Tan
1349 EDCE88 Pale Yellow
1350 B5A348 Green / Gold
1351 145A4A Green Bay
1352 B88B30 Black Eyed Susie
1353 4F6B80 Slate Blue
1354 CC4B6D Cerise
1356 B599A1 Rose Beige
1357 484634 Green
1358 774D4D Dark Brown
1359 CF982D Pollen Gold
1360 7691A1 Country Blue
1361 5E605E Medium Grey
1362 514C5E Light Midnight
1363 798191 Purple Cloud
1364 47596E Lake Blue
1365 40495F Light Midnight
1366 2C356B Violet Blue
1367 2D2F37 Navy
1368 2A374A Blue Ribbon
1369 3A793E Kelly
1370 234F3B Evergreen
1371 20544E Green
1372 F0A653 Scholastic
1373 599AB5 Ozone
1374 602C31 Warm Wine
1375 3C7D9E Pale Purple
1376 234D67 Salem Blue
1377 71AC6B Neon Green
1378 DD3823 Sunkist
1379 E15445 Coral
1380 009986 Bluestone
1381 8C2842 Cabernet
1382 653D47 Dark Maroon
1383 9C1F54 Cherrystone
1384 6E2B38 Wine
1385 612533 Wine
1386 4D303D Plum
1387 74677E Light Grape
1388 5C3551 Medium Purple
1389 732E4A Brushed Burgundy
1390 2C453D Dark Green
1391 4E6B61 Green Forest
1392 6A7A6A Harbor Green
1393 414137 Hedge
1394 505443 Green / Yellow
1395 3D493F Mitchell Green
1396 516150 Water Lilly
1397 21453B Evergreen
''',
    'floriani': '''
101 F3E9EE Pale Pink
1011 FAD1CF Rose Carolina
1013 F25F72 Iceland
1014 EF5367 Dusty Rose
102 F5D6E4 Light Pink
1021 F8E5DC Buff
103 FDA5B9 Pink
104 F77E9A Rosetta
105 EF4B75 Laurel Pink
1051 D91F1C Singapore Sunset
1053 E41E1A Saffron
106 EE476C Dark Pink
1081 F9C8CD Pink Rose
1082 FA8F9C Rose Cerise
1083 EC3F66 Begonia
1084 E61E3D Hibiscus
1085 DF1D32 Violet Red
1086 CD1220 Raspberry
110 E2265C Pale Peach
1107 ED455B Shrimp
111 FADDCB Light Peach
1119 F26374 Impatients
1120 DD2E4B Lafayette Rose
1121 C72635 China Rose
1122 BC222C Marie Antoinette
116 F5E4E2 Peach Blossom
117 FDBAC0 Misty Pink
1182 B62F3A Currant
123 F3D9E6 Pink Mist
125 F88AA9 Bright Pink
127 EB386C Hot Pink
128 E93068 Scorching Pink
129 C4113C Deep Pink
131 ECB7CE Light Lilac
133 C46790 Powder Puff
135 B42E66 Renaissance
137 8F194A Fandango
140 FACCC4 Light Coral
141 F9988C Coral
143 F6695A Dark Coral
145 E93235 Rust
147 E5212A Terra Cotta
155 E6253E Martha Washington
156 E62237 Persimmon
1586 9A1422 Cabernet
1600 E77D7F Light Mulberry
1602 BF535D Cameo
1603 A53543 Dark Mulberry
163 FBC9C0 Fleshtone
165 C25A5A Mauve
167 A4282D Deep Mauve
170 F67D56 Cantalope
172 EC392A Orange
180 FAC7B1 Pink Flesh
182 F8776E Misty Maize
184 EF4B48 Salmon
186 E62627 Copper
188 E2192D Iron Rust
190 B01114 Scarlet
1900 FABFC4 Petunia
1902 E57481 Roseleaf
1904 DB5661 Pansies Perfections
1906 D13949 Purple Pansies
1908 B21F38 Dark Pansies
1910 832132 Paternina
192 991213 Deep Rust
194 911215 Burgundy
196 8E1C21 Old Roseleaf
198 72171D Wine
200 066D42 True Green
201 91B896 Seafrost
2011 A0A53F Light Olive
2013 6E7B28 Avocado
2015 545722 Pation Green
203 608C6F Moss
2040 009999 Blue Azure
2042 00979B Aquamarine
205 11573A Willow Green
206 274421 Wreath Green
210 9C872B Miranda Green
214 776218 Basil
218 584C16 Maui Green
219 A6DFD6 Green Mist
220 68C5BC Wintergreen
221 25897C Neptune
222 21766D Teal
223 206E69 Dark Teal
228 B8DF80 Cape Green
229 5BB54E Lime
231 46AB4D Sour Apple
232 049745 Spring Green
233 077F4A Irish Green
236 C4C67A Ashen Green
237 75853D Bean Green
238 6D9041 Olive Drab
243 DDF5C8 Winter Spring
244 BCD898 Celery
245 729C5E Woodland Green
247 576B3C Ivy
248 5C6C42 Hunter Green
251 F4FDC4 Flite Green
252 CDDEBD Spearmint
253 4AB389 Pale Green
255 1C8768 Evergreen
257 4D513F Holly Green
261 8ED4AD Mint
262 37AC74 Nile
263 1AA26E Pale Jade
264 0D7F54 Medium Green
265 0D5A41 Dinosaur Green
266 0E4437 Emerald Green
273 B9CF4F Key Lime
275 A4B948 Mineral Green
277 5B6834 Green Meadow
283 CEC534 Green Gold
284 B29F20 Scotch Green
285 867B20 Parsley
291 5DBEBA Seaform
292 1E6C64 Peppermint
293 154B46 Blue Spruce
294 262E37 Pine Green
307 232F5A Rocket Blue
308 222754 Dark Blue
310 5AB3C6 Colony Blue
312 368CA4 Gettysburg
314 315A6A Federal Blue
332 3E75A6 Periwinkle
333 2A4A71 Baltic Blue
334 223358 Concord Blue
335 1C1D43 Midnight Blue
342 5C777A Slate Blue
344 2E2F34 Pilgrim Blue
357 201C49 Navy Blue
358 1F143B Navy Satin
358S 40425F Midnight Navy
360 210F1A Dark Navy
361 CEEEF2 Light Blue
362 4EA9D9 Pastel Blue
363 4C92CE Columbia Blue
364 386395 Starlight Blue
365 3C669E Medium Blue
366 2E4075 Bluejay
367 2E4176 Blueberry
368 231A55 Royal Blue
369 8BD3E4 Blue Frost
370 48ABCD Mint Julep
371 4CA2D3 Tahoe Blue
372 4886C2 Blue Pacific
373 3F73AA California Blue
376 0094AB Indian Ocean
378 007B94 Deep Sea Turquiose
383 ACEEF9 Venice Blue
384 0085B0 Cascade
385 006881 Niagara
391 008191 Beryl Blue
392 006774 Honey Bird
393 00434B Italian Blue
411 BCB7A0 Palm Leaf
413 7D775D Old Silver
415 524737 Westpoint
416 38382F Penguin
421 E1D1A1 Wood Ash
422 AE9860 Lime Gray
423 97844F Earth Gray
434 7AA3A1 Pewter
436 272A2A Graphite
451 BF9A8C Light Taupe
452 89716A Taupe
453 604A46 Dark Taupe
483 CCDADA Light Gray
484 748C8D Country Gray
485 788285 Gray
486 4D4344 Slate Gray
487 555553 Gun Metal Gray
488 3B3539 Dark Gray
489 322326 Charcoal Gray
501 F5E27C Chrome Lemon
502 F8BE5B Dandelion
503 F29A4C Sunflower
512 FE8342 Primrose Jasmine
514 D25A34 Golden Glow
516 E56C38 Dark Goldenrod
521 FFF4A2 Cornsilk
522 FFE564 Straw
523 FFC446 Goldenrod
524 FFB33C Old Athletic Gold
525 FF9E44 Athletic Gold
526 FF6634 Bijol
531 FFFCCD Vanilla
532 FFC467 Sunrise
533 FFB148 Apricot
534 FF8435 Pumpkin
535 FF783B Golden Poppy
537 FF5528 Carrot
540 FFF6CB Cream
542 FFF266 Cockatoo
544 FFE02B Amber Yellow
546 FFE732 Snapdragon
560 FFDE63 Vegas Gold
561 FFB73E Lion Mane
562 EB912C Walnut Taffy
563 C06218 Old Gold
564 AF6215 Bran
565 795113 Harvest
601 D86392 Zephyr
603 740E48 Plum Pewter
605 650736 Grape
612 869CB8 Lilac Blue
614 5A5C84 Slate Lilac
616 392D54 Tyrian Blue
622 C5C0E3 Geisha
624 A97BAF Afterglow
626 753774 Deep Iris
632 865E6D Grape Ice
635 36192E Arab Plum
653 C97FA4 Spring Beauty
654 79233F Orchid
661 9A7FB9 Light Violet
663 7D509B Violet
665 501A75 Deep Violet
6655 42071C Ophelia
672 CEBAD8 Amethyst
673 934E90 Lavender
674 86337B Russian Violet
675 772271 Luxury
676 541C49 Royal Purple
687 704C9A Voilet Blue
688 553783 Grape Jelly
689 3D2256 Concord Grape
694 7B2175 Viking Purple
695 5F2373 Purple Passion
696 4C1654 Regal Purple
700 E41C17 Mars Red
702 E21916 Fire Engine Red
703 E62423 Ruby Red
711 DB7525 Inca Gold
713 99370F Antique Bronze
715 7C221A Jamoca
721 E8D790 Golden Sand
723 D0AC66 Birch
730 FDFCFC Off White
731 F5F6E4 Sandstone
733 F3E8B8 Sudan
734 F0D798 Oak Buff
735 DEB76B Aztec Tan
737 945F32 Indian Spice
738 A54126 Arab Tan
739 4A321E Cleveland
741 EAB67F Pottery Buff
743 D3965B Old World Buff
745 95552A Harvest Brown
749 42241D Mahogany
751 E9B058 Sweet Melon
752 E9A34C Aurora Orange
753 E6913C Orange Peel
755 E2501F Burnt Orange
765 392D54 Satin Sheet
767 C8754A Muted Spice
769 802512 Dark Cinnamon
783 EFAB79 Sahara Tan
784 C9662E Light Sienna
785 B54A1F Sienna Brown
786 AD3D1B Berkshire Brick
792 E8B9A0 Shasta Pink
794 A86547 Flagstone Clay
796 7D3421 Provincial Rose
800 FBFDFC Pure White
801 FAFBFB Ice Cap
811 F3EBCF Angora White
813 BFB789 Frontier Tan
815 B29F62 Deep Clay
842 D5C68D Willow Leaf
844 9A713A African Safari
850 FDFCFC Lamp Light
900 000000 Black
K07 3E72A7 Solar Blue
K33 53BBC8 Blue Harmony
K37 2B8887 Aqua
K38 450A72 Deep Violet Purple
Y40 E2265C Pink Passion
''',
}
