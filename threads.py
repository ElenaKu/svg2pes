"""
Thread brands: match the design colours to real threads you can buy.

    --threads design             exact design colours, as before (default)
    --threads madeira-polyneon   Madeira Polyneon 40 (polyester)
    --threads madeira-rayon      Madeira Classic Rayon 40
    --threads floriani           Floriani Polyester
    --threads brother            Brother Embroidery Thread (the machine's own chart)
    --threads isacord            Isacord Polyester 40
    --threads dmc                DMC embroidery floss (hand-embroidery numbers, for buyers who
                                 match colours to floss)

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
    'brother': ('Brother Embroidery Thread', 'Brother', 'Embroidery'),
    'isacord': ('Isacord Polyester 40', 'Isacord', 'Polyester 40'),
    'dmc': ('DMC Embroidery Floss', 'DMC', 'Mouline'),
}
CHOICES = ['design'] + list(BRANDS)
_cache = {}


def add_arguments(ap):
    ap.add_argument('--threads', choices=CHOICES, default='design',
                    help='thread brand: design = exact design colours (default); otherwise every colour is '
                         'replaced by the nearest thread of Madeira Polyneon, Madeira Classic Rayon, '
                         'Floriani Polyester, Brother Embroidery, Isacord Polyester or DMC floss, with its number '
                         'and name in the PES')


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
    'brother': '''
900 000000 Black
001 F0F0F0 White
800 ED171F Red
085 F993BC Pink
086 F64A8A Deep Rose
124 FDD9DE Flesh Pink
107 C70156 Dark Fuchsia
030 FE370F Vermilion
807 F73866 Carmine
869 770176 Royal Purple
620 913697 Magenta
079 FCBBC4 Salmon Pink
333 B54C64 Amber Red
202 F0F970 Lemon Yellow
205 FFFF00 Yellow
206 FFD911 Harvest Gold
208 FEBA35 Orange
126 FEB343 Pumpkin
209 FE9E32 Tangerine
010 FFFFB3 Cream Brown
812 FFF08D Cream Yellow
348 D0A660 Khaki
214 E8A900 Deep Gold
328 BA9800 Brass
307 FEE3C5 Linen
058 2A1301 Dark Brown
337 D15C00 Reddish Brown
339 D15400 Clay Brown
843 EFE3B9 Beige
399 D8CCC6 Warm Gray
330 7D6F00 Russet Brown
323 B27624 Light Brown
542 A8DDC4 Seacrest
502 9ED67D Mint Green
509 66BA49 Leaf Green
519 132B1A Olive Green
517 435607 Dark Olive
534 008777 Teal Green
507 00673E Emerald Green
808 003822 Deep Green
027 E3F35B Fresh Green
513 70BC1F Lime Green
515 2F7E20 Moss Green
405 0A55A3 Blue
406 0B3D91 Ultramarine
017 A8DEEB Light Blue
019 2584BB Sky Blue
420 095BA6 Electric Blue
415 134A76 Peacock Blue
007 0E1F7C Prussian Blue
070 4B6BAF Corn Flower
810 E49ACB Light Lilac
612 915FAC Lilac
613 6A1C8A Violet
614 4E2990 Purple
804 B2AFD4 Lavender
607 686AB0 Wistaria Violet
704 4F5556 Pewter
707 293133 Dark Gray
005 A8A8A8 Silver
817 878787 Gray
''',
    'isacord': '''
0003 E9E8DE Ghost White
0010 FFFFFA Silky White
0015 FFFFFF White
0017 FFFFFF Paper White
0020 000000 Black
0101 FFFFF5 Eggshell
0105 ADB4B9 Ash Mist
0108 999999 Cobblestone
0111 7F7F7F Whale
0112 7F7F7F Leadville
0124 CCCCB9 Fieldstone
0128 616359 Navajo
0131 AFAFB4 Smoke
0132 565959 Dark Pewter
0134 3D3E3E Smoky
0138 525B60 Heavy Storm
0142 B2B2B2 Sterling
0145 D6D6D8 Skylight
0150 BEBEB4 Mystik Grey
0151 BAAA9E Cloud
0152 8C877D Dolphin
0182 D6D3D6 Saturn Grey
0184 E0D1C6 Pearl
0220 FFFF66 Sunbeam
0221 E6F066 Light Brass
0230 FCF38D Easter Dress
0232 FFE68C Seaweed
0250 FFFFCC Lemon Frost
0270 FFFFE1 Buttercream
0310 FFFF66 Yellow
0311 FFE600 Canary
0345 A59933 Moss
0352 E6F082 Marsh
0442 CCCC33 Tarnished Gold
0453 BCAD75 Army Drab
0454 686643 Olive Drab
0463 728470 Cypress
0465 737333 Umber
0501 FFED38 Sun
0506 FFF066 Yellow Bird
0520 FFFF99 Daffodil
0532 F0DCAA Champagne
0542 CCB900 Ochre
0546 CCB441 Ginger
0552 CCB487 Flax
0555 7F7B6C Light Sage
0576 3C302E Very Dark Brown
0600 FFFF00 Citrus
0605 FFF000 Daisy
0608 FFDC00 Sunshine
0630 FFFA99 Buttercup
0640 FFF0CC Parchment
0643 BDA66D Barewood
0651 DDCCA5 Cornsilk
0660 FFFACC Vanilla
0670 FFFFF0 Cream
0672 E1CCB4 Baquette
0674 69685B Armour
0700 FFAD14 Bright Yellow
0702 FFE64B Papaya
0703 FFCC46 Orange Peel
0704 F5F066 Gold
0713 FFF354 Lemon
0721 B38533 Antique
0722 99826E Khaki
0731 CBA05B Applesauce
0741 DEBE69 Wheat
0747 8C7832 Golden Brown
0761 F5EBCC Oat
0763 7B715D Dark Rattan
0776 877866 Sage
0781 F0DDC0 Candlewick
0800 FFF500 Goldenrod
0811 FFCC00 Candlelight
0821 F0CC33 Honey
0822 E6CC6E Palomino
0824 E17F3D Liberty Gold
0832 CCAA78 Sisal
0842 F0BE82 Toffee
0851 F0CC91 Old Gold
0853 AA8C66 Pecan
0861 DDCCA5 Tantone
0862 A39687 Wild Rice
0870 FFFAE6 Muslin
0873 C3B9A0 Stone
0874 BEA091 Gravel
0904 D88C02 Spanish Gold
0922 AF7505 Ashley Gold
0931 BC6D0A Honey Gold
0932 B99933 Nutmeg
0933 996633 Redwood
0934 CCB499 Fawn
0940 CC9933 Autumn Leaf
0941 B48246 Golden Grain
0945 8C6E46 Pine Park
0970 FFFFE6 Linen
1030 EEA766 Passion Fruit
1032 AD7829 Bronze
1055 996633 Bark
1060 FFE6B9 Shrimp Pink
1061 C8AF8C Taupe
1102 FFAA33 Pumpkin
1106 FF7F1E Orange
1114 F09646 Clay
1115 9E540A Copper
1120 FFBC21 Sunset
1123 C1A875 Caramel Cream
1133 D1A261 Peru
1134 8C5933 Light Cocoa
1140 E1DCAF Meringue
1141 E8B282 Tan
1154 8C5933 Penny
1172 F0E1CC Ivory
1200 F98B43 Sunset Orange
1220 FFBE66 Apricot
1233 7F4D2C Pony
1300 FF9933 Tangerine
1301 D14414 Paprika
1304 FF7D00 Red Pepper
1305 FF8C00 Fox Fire
1306 F95951 Devil Red
1310 E55A00 Hunter Orange
1311 F08C4B Date
1312 9B301C Burnt Orange
1321 D25E1E Dark Orange
1322 8A4C34 Dirty Penny
1332 BC4F46 Harvest
1334 CC6633 Spice
1335 A32638 Dark Rust
1342 BE7D41 Rust
1344 643928 Coffee Bean
1346 875A2D Cinnamon
1351 FFC399 Starfish
1352 FFB482 Salmon
1355 996633 Fox
1362 FFD7A5 Shrimp
1366 6E3300 Mahogany
1375 282821 Dark Charcoal
1430 FFA57D Melon
1514 9B301C Brick
1521 E23D28 Flamingo
1526 7C362D Apple Butter
1532 FFB9AA Coral
1543 7C4C46 Rusty Rose
1565 66594C Espresso
1600 EB8C73 Spanish Tile
1701 FF6633 Red Berry
1703 FF0000 Poppy
1704 E8112D Candy Apple
1720 D82C30 Not Quite Red
1725 DC6633 Terra Cotta
1753 EB5D70 Strawberries n' Cream
1755 F0DCDC Hyacinth
1760 F5CCAF Twine
1761 FFDCD2 Tea Rose
1776 312E2F Blackberry
1800 EA0000 Wildfire
1805 C10538 Strawberry
1840 FFAFAF Corsage
1860 FFF5F0 Shell
1874 827263 Pewter
1876 7D5A32 Chocolate
1900 F00066 Geranium
1902 CC0000 Poinsettia
1903 E5053A Lipstick
1904 BF0A30 Cardinal
1906 CC3366 Tulip
1911 AA0033 Foliage Rose
1912 AF004B Winterberry
1913 CC3300 Cherry
1921 D28282 Blossom
1940 FF0093 Chrysanthemum
1950 D6009E Tropical Pink
1972 8C8984 Silvery Grey
2011 992135 Fire Engine
2022 8C2633 Rio Red
2051 DCB4B4 Teaberry
2101 A80C35 Country Red
2113 752633 Cranberry
2115 7A2638 Beet Red
2123 870033 Bordeaux
2152 FF99AA Heather Pink
2153 DC99A0 Dusty Mauve
2155 FFCCCC Pink Tulip
2160 FADCDC Iced Pink
2166 EED4E3 Flesh
2170 FFFAF5 Chiffon
2171 FFF5FA Blush
2211 762348 Pomegranate
2220 FFA0CC Tropicana
2222 994B66 Burgundy
2224 7A2638 Claret
2241 CC8C96 Mauve
2250 FFCCD7 Petal Pink
2300 FF3399 Bright Ruby
2320 DC6682 Raspberry
2333 993366 Wine
2336 512D44 Maroon
2363 FFEBEB Carnation
2500 B95082 Boysenberry
2504 A3057F Plum
2506 AF3C78 Cerise
2508 BC3F88 Hot Pink
2520 FFCCB4 Garden Rose
2521 E23C73 Fuchsia
2530 F389B2 Rose
2532 DB6BA1 Pretty In Pink
2550 FFAADC Soft Pink
2560 FFB9CC Azalea Pink
2564 5A5E61 Titanium
2576 4A4557 Greyhound
2600 CC6699 Dusty Grape
2640 E1AAF5 Frosted Plum
2650 FFCCE6 Impatiens
2655 EBCCD7 Aura
2674 8C8C96 Steel
2702 452B66 Grape Jelly
2704 650765 Purple Passion
2711 99007D Dark Current
2715 990099 Pansy
2720 73004F Sangria
2723 8F3377 Peony
2732 9B5BAA Frosted Orchid
2762 A9919C Misty Rose
2764 B7728E Violet
2776 3E3F41 Black Chrome
2810 CC66CC Orchid
2830 CC8CCC Wild Iris
2864 514F63 Columbine
2900 59118E Deep Purple
2905 8E47AD Iris Blue
2910 AA72BF Grape
2920 8977BA Purple
2944 312432 Scrumptious Plum
2953 393457 Concord Fog
2954 2B253E Aubergine
3030 B4A0C0 Amethyst
3040 EBCCF5 Lavender
3045 E6BEDC Cachet
3062 757A8F Cinder
3102 4B0099 Provence
3110 783399 Dark Ink
3114 442359 Purple Twist
3130 8A8DC2 Dawn of Violet
3210 6959CD Blueberry
3211 624A93 Twilight
3241 D2AAD2 Amethyst Frost
3251 A893AD Haze
3265 4B4F58 Slate Gray
3274 656C74 Battleship Gray
3323 500078 Delft
3331 AFAAFF Cadet Blue
3332 3E5AA0 Forget Me Not
3333 1E1C77 Fire Blue
3335 003893 Flag Blue
3344 0C3844 Midnight
3350 CAD5F0 Lavender Whisper
3353 00007D Light Midnight
3355 000066 Dark Indigo
3363 242E46 Midnight Blue
3410 4F6DA1 Rich Blue
3444 505A66 Concord
3450 9DA5CA Lavendar
3510 0000FF Electric Blue
3522 2D338E Blue
3536 660066 Heraldic
3541 9900CC Venetian Blue
3543 3300CC Royal Blue
3544 003893 Sapphire
3554 02283A Navy
3572 9DACB9 Summer Grey
3574 202730 Darkest Blue
3600 6666CC Nordic Blue
3611 7D66FF Blue Ribbon
3612 2D338E Starlight Blue
3622 3044B5 Imperial Blue
3630 7AACE7 Sweet Boy
3631 4C71A0 Tufts Blue
3640 99BADD Lake Blue
3641 AAB4D7 Wedgewood
3644 0E3858 Royal Navy
3645 2B3751 Prussian Blue
3650 F0F5FA Ice Cap
3652 93B7D1 Baby Blue
3654 3A526C Blue Shadow
3666 28303A Space
3713 3371AE Cornflower Blue
3730 99C6F0 Something Blue
3732 00334C Slate Blue
3743 50667D Harbor
3750 B7CCDB Winter Frost
3761 F0FAFF Winter Sky
3770 D6D8D3 Oyster
3810 7899BE Laguna
3815 008ED6 Reef Blue
3820 96BEE6 Celestial
3830 5397BD Surfs' Up
3840 EBFAFF Oxford
3842 78828C Copenhagen
3852 637683 Manatee
3900 007FCC Cerulean
3901 3399CC Tropical Blue
3902 005BBF Colonial Blue
3910 99CCF0 Crystal Blue
3951 B4C8E1 Azure Blue
3953 7D7D8C Ocean Blue
3962 CCE1F5 River Mist
3963 C8E4F5 Hint of Blue
3971 CCCCCC Silver
4010 00BECC Caribbean Blue
4032 6699AF Teal
4033 005473 Tartan Blue
4071 F5F5FA Glacier Green
4073 9B9993 Metal
4074 596468 Dimgray
4101 00A5B4 Wave Blue
4103 00A3D1 California Blue
4111 00EBFF Turquoise
4113 78BECC Alexis Blue
4116 006D75 Dark Teal
4133 336673 Deep Ocean
4152 80B5BD Serenity
4174 555555 Charcoal
4220 00CCCC Island Green
4230 AFFFFF Aqua
4240 CCFFFF Spearmint
4250 DCFFFA Snomoon
4410 00A0BA Aqua Velva
4421 33B4BE Light Mallard
4423 009BAA Marine Aqua
4425 0CC28C Dark Aqua
4430 99F0DC Island Waters
4442 0C9487 Deep Sea Blue
4452 1EC2A6 Truly Teal
4515 336666 Spruce
4531 339999 Caribbean
4610 2FB9A5 Deep Aqua
4620 33CCB4 Jade
4625 005951 Seagreen
4643 4B787D Amazon
4644 668273 Mallard
4740 88D5C6 Aquamarine
4752 85ABA7 Vintage Blue
4952 93CEC8 Mystic Blue
5005 006056 Rain Forest
5010 009987 Scotty Green
5050 DCFFE6 Luster
5100 00A578 Green
5101 33AF99 Dark Jade
5115 33CCA5 Baccarat Green
5210 33CC99 Trellis Green
5220 A0CCB4 Silver Sage
5230 99F0CC Bottle Green
5233 266659 Field Green
5324 024930 Bright Green
5326 007350 Evergreen
5335 00493F Swamp
5374 003C14 Forest Green
5411 008751 Shamrock
5415 007A3D Irish Green
5422 3CAF78 Swiss Ivy
5440 81DF95 Mint
5450 A6D8B1 Basic Seafoam
5500 1CCE28 Limedrop
5510 339E35 Emerald
5513 009E0F Ming
5515 00A45A Kelly
5531 99CC66 Pear
5542 648270 Garden Moss
5552 9EAA99 Palm Leaf
5555 234F33 Deep Green
5565 183823 Enchanting Forest
5610 B4F082 Bright Mint
5613 00B760 Light Kelly
5633 669933 Lime
5643 215B33 Green Dust
5650 E1FFCC Spring Frost
5664 779182 Willow
5743 526C51 Asparagus
5822 AFCC82 Kiwi
5830 DCFFB9 Chartreuse
5832 9CBD54 Celery
5833 99BE33 Limabean
5866 5A3C00 Herb Green
5912 9EC400 Erin Green
5933 8CA05A Grasshopper
5934 999933 Moss Green
5940 D9FF42 Sour Apple neon
5944 506E33 Backyard Green
6010 FFFF3F Mountain Dew neon
6011 BEE76E Tamarack
6031 DAE056 Limelight
6043 727715 Yellowgreen
6051 E1FF99 Jalapeno
6071 B7B496 Old Lace
6133 99992D Caper
6151 EDEDB1 Lemongrass
6156 736628 Olive
''',
    'dmc': '''
White FFFFFF White
Ecru E9E9D4 Ecru
208 945B80 Lavender Very Dark
209 CE94BA Lavender Dark
210 ECCFE1 Lavender Medium
211 F3DAE4 Lavender Light
221 9C294A Shell Pink Very Dark
223 DB8073 Shell Pink Light
224 FFC7B0 Shell Pink Very Light
225 FFF0E4 Shell Pink Ultra Very L
300 8F3926 Mahogany Very Dark
301 D16654 Mahogany Medium
304 BC0061 Christmas Red Medium
307 FFE76D Lemon
309 D62B5B Rose Dark
310 000000 Black
311 004F61 Navy Blue Medium
312 3A5467 Navy Blue Light
315 A35A5B Antique Mauve Very Dark
316 DC8D8D Antique Mauve Medium
317 A78B88 Pewter Grey
318 C5C6BE Steel Grey Light
319 555F52 Pistachio Green Very Dark
320 8A9978 Pistachio Green Medium
321 E71261 Christmas Red
322 516D87 Navy Blue Very Light
326 BC1641 Rose Very Dark
327 3D0067 Violet Dark
333 7F5482 Blue Violet Very Dark
334 738CAA Baby Blue Medium
335 DB244F Rose
336 244967 Navy Blue
340 A279A4 Blue Violet Medium
341 91B4C5 Blue Violet Light
347 C22443 Salmon Very Dark
349 DC3D5B Coral Dark
350 ED455A Coral Medium
351 FF8087 Coral
352 FF9D90 Coral Light
353 FFC4B8 Peach Flesh
355 BD492F Terra Cotta Dark
356 E2725B Terra Cotta Medium
367 5F705B Pistachio Green Dark
368 B5CEA2 Pistachio Green Light
369 F3FAD1 Pistachio Green Very Light
370 B88A57 Mustard Medium
371 C49B64 Mustard
372 CBA26B Mustard Light
400 9D3C27 Mahogany Dark
402 FFBEA4 Mahogany Very Light
407 C2654C Sportsman Flsh Very D
413 6D5F5F Pewter Grey Dark
414 A78B88 Steel Grey Dark
415 DDDDDA Pearl Grey
420 8C5B2B Hazel Nut Brown Dark
422 EDAC7B Hazel Nut Brown Light
433 975414 Brown Medium
434 B26746 Brown Light
435 BB6B39 Brown Very Light
436 E79873 Tan
437 EEAB79 Tan Light
444 FFB000 Lemon Dark
445 FFFFBE Lemon Light
451 B3978F Shell Grey Dark
452 D2B9AF Shell Grey Medium
453 EBCFB9 Shell Grey Light
469 74725C Avocado Green
470 858F6C Avocado Green Light
471 B0BB8C Avocado Green Very Light
472 EEFFB6 Avocado Green Ultra Light
498 BB0061 Christmas Red Light
500 2B3929 Blue Green Very Dark
501 435549 Blue Green Dark
502 869E86 Blue Green
503 C3CEB7 Blue Green Medium
504 CEDDC1 Blue Green Light
517 107F87 Wedgewood Medium
518 66949A Wedgewood Light
519 C2D1CF Sky Blue
520 374912 Fern Green Dark
522 9FA98E Fern Green
523 ACB78E Fern Green Light
524 CDB69E Fern Green Very Light
535 555559 Ash Grey Very Light
543 EFD6BC Beige Brown Ultra Very Light
550 6D1261 Violet Very Light
552 925582 Violet Medium
553 A06492 Violet
554 F3CEE1 Violet Light
561 3B604C Jade Very Dark
562 618661 Jade Medium
563 B6D4B4 Jade Light
564 D6E6CC Jade Very Light
580 006700 Moss Green Dark
581 979831 Moss Green
597 809784 Turquoise
598 D0DFCD Turquoise Light
600 D0396A Cranberry Very Dark
601 DE3969 Cranberry Dark
602 E7547A Cranberry Medium
603 FF738C Cranberry
604 FFBDCA Cranberry Light
605 FFCFD6 Cranberry Very Light
606 FF0000 Bright Orange Red
608 FF5B00 Bright Orange
610 976854 Drab Brown Very Dark
611 9E6D5B Drab Brown Dark
612 CB9867 Drab Brown Medium
613 DBB07A Drab Brown Light
632 A24D34 Negro Flesh Medium
640 A3A39D Beige Grey Very Dark
642 AEB0AA Beige Grey Dark
644 E0E0D7 Beige Grey Medium
645 717171 Beaver Grey Very Dark
646 797979 Beaver Grey Dark
647 BEBEB9 Beaver Grey Medium
648 CACACA Beaver Grey Light
666 D52756 Christmas Red Light
676 FFCE9E Old Gold Light
677 FFE7B6 Old Gold Very Light
680 D18C67 Old Gold Dark
699 005B06 Chirstmas Green
700 00602F Christmas Green Bright
701 4F6C45 Christmas Green Light
702 4F7942 Kelly Green
703 79904C Chartreuse
704 A5A467 Chartreuse Bright
712 F5F0DB Cream
718 DB3779 Plum
720 C8242B Orange Spice Dark
721 FF7361 Orange Spice Medium
722 FF926D Orange Spice Light
725 FFC87C Topaz
726 FFE080 Topaz Light
727 FFEBA8 Topaz Very Light
729 F3B080 Old Gold Medium
730 847711 Olive Green Very Dark
731 7B770A Olive Green Dark
732 807D15 Olive Green
733 9E9E07 Olive Green Medium
734 BAC405 Olive Green Light
738 F4C38B Tan Very Light
739 F4E9CA Tan Ultra Very Light
740 FF8313 Tangerine
741 FF8E04 Tangerine Medium
742 FFB755 Tangerine Light
743 FFE692 Yellow Medium
744 FFEFAA Yellow Pale
745 FFF0C5 Yellow Light Pale
746 F6EADB Off White
747 F0F7EF Sky Blue Very Light
754 FBE3D1 Peach Flesh Light
758 FFB193 Terra Cotta Very Light
760 F9A092 Salmon
761 FFC9BC Salmon Light
762 E8E8E5 Pearl Grey Very Light
772 E7F9CB Pine Green Light
775 F7F6F8 Baby Blue Very Light
776 FFB1AE Pink Medium
778 FFC7B8 Antique Mauve Very Light
780 B5622E Topaz Ultra Very Dark
781 B56B38 Topaz Very Dark
782 CC7742 Topaz Dark
783 E19255 Topaz Medium
791 47375D Cornflower Blue VeryD
792 616180 Cornflower Blue Dark
793 938BA4 Cornflower Blue Medium
794 BBD0DA Cornflower Blue Light
796 1E3A5F Royal Blue Dark
797 1E4263 Royal Blue
798 67738D Delft Dark
799 849CB6 Delft Medium
800 E9EEE9 Delft PALE
801 7B4714 Coffee Brown Dark
806 1E8285 Peacock Blue Dark
807 80A7A0 Peacock Blue
809 BEC1CD Delft
813 AFC3CD Blue Light
814 A20058 Garnet Dark
815 A6005B Garnet Medium
816 B3005B Garnet
817 DB1855 Coral Red Very Dark
818 FFEAEB Baby Pink
819 F8F7DD Baby Pink Light
820 1E3655 Royal Blue Very Dark
822 F2EADB Beige Grey Light
823 000049 Navy Blue Dark
824 476174 Blue Very Dark
825 556C80 Blue Dark
826 738A99 Blue Medium
827 D5E7E8 Blue Very Light
828 EDF7EE Blue Ultra Very Light
829 825A08 Golden Olive Very Dark
830 885F12 Golden Olive Dark
831 906712 Golden Olive Medium
832 B27737 Golden Olive
833 DBB680 Golden Olive Light
834 F2D18E Golden Olive Very Light
838 5E381B Beige Brown Very Dark
839 6D4227 Beige Brown Dark
840 80551E Beige Brown Medium
841 BC866B Beige Brown Light
842 DBC2A4 Beige Brown Very Light
844 6B6766 Beaver Brown Ultra Dark
868 995C30 Hazel Nut Brown Very Dark
869 995C30 Hazel Nut Brown Very Dark
890 4F564C Pistachio Green Ultra Dark
891 F13154 Carnation Dark
892 F95A61 Carnation Medium
893 F3959D Carnation Light
894 FFC2BF Carnation Very Light
895 595C4E Hunter Green Very Dark
898 763713 Coffee Brown Very Dark
899 E96D73 Rose Medium
900 CE2B00 Burnt Orange Dark
902 8A184D Granet Very Dark
904 4E5F39 Parrot Green Very Dark
905 627739 Parrot Green Dark
906 8FA359 Parrot Green Medium
907 B9C866 Parrot Green Light
909 316955 Emerald Green Very Dark
910 30745B Emerald Green Dark
911 318061 Emerald Green Medium
912 739E73 Emerald Green Light
913 99BC95 Nile Green Medium
915 AA185B Plum Dark
917 AB165F Plum Medium
918 A8444C Red Copper Dark
919 B44B52 Red Copper
920 C55E58 Copper Medium
921 CE675B Copper
922 ED8673 Copper Light
924 566364 Grey Green Very Dark
926 607473 Grey Green Light
927 C8C6C2 Grey Green Light
928 E1E0D8 Grey Green Very Light
930 667A8C Antique Blue Dark
931 7C8791 Antique Blue Medium
932 B6BAC2 Antique Blue Light
934 3E3B28 Black Avocado Green
935 433F2F Avocado Green Dark
936 454531 Avocado Green Very D
937 495637 Avocado Green Medium
938 632710 Coffee Brown Ultra Dark
939 000031 Navy Blue Very Dark
943 00A275 Aquamarine Medium
945 FFCEA4 Flesh Medium
946 F44900 Burnt Orange Medium
947 FF5B00 Burnt Orange
948 FFF3E7 Peach Flesh Very Light
950 EFA27F Sportsman Flesh
951 FFE5BC Flesh
954 AAD5A4 Nile Green
955 D6E6CC Nile Green Light
956 FF6D73 Geranium
957 FFCCD0 Gernanium Pale
958 00A082 Sea Green Dark
959 ABCEB1 Sea Green Medium
961 F36C7B Dusty Rose Dark
962 FD868D Dusty Rose Medium
963 FFE9E9 Dusty Rose Ultra Very L
964 D0E0D2 Sea Green Light
966 CED5B0 Baby Green Medium
970 FF7518 Pumpkin Light
971 FF6A00 Pumpkin
972 FF9200 Canary Dark
973 FFC243 Canary BRT
975 9E4312 Golden Brown Dark
976 F68D39 Golden Brown Medium
977 FFA449 Golden Brown Light
986 3A5241 Forest Green Very Dark
987 536149 Forest Green Dark
988 86916E Forest Green Medium
989 86996E Forest Green
991 2F5B49 Aquamarine Dark
992 92B7A5 Aquamarine
993 C0E0C8 Aquamarine Light
995 007B86 Electric Blue Dark
996 AADEE1 Electric Blue Medium
3011 7B7711 Khaki Green Dark
3012 B5AA59 Khaki Green Medium
3013 CCC481 Khaki Green Light
3021 735B5D Brown Grey Very Dark
3022 ACACAA Brown Grey Medium
3023 C6BEAD Brown Grey Light
3024 D2D0CD Brown Grey Very Light
3031 543817 Mocha Brown Very Dark
3032 BC9C78 Mocha Brown Medium
3033 EFDBBE Mocha Brown Very Light
3041 BE9BA7 Antique Violet Medium
3042 E1CDC8 Antique Violet Light
3045 D89769 Yellow Beige Dark
3046 E5C18B Yellow Beige Medium
3047 FFECD3 Yellow Beige Light
3051 554900 Green Grey Dark
3052 898D72 Green Grey Medium
3053 BBB394 Green Grey
3064 C2654C Dessert Sand
3072 E9E9DF Beaver Grey Very Light
3078 FFFFDC Golden Yellow Very Light
3325 CAE2E5 Baby Blue Light
3326 FF9D96 Rose Light
3328 BC4055 Salmon Dark
3340 FF7B67 Apricot Medium
3341 FFACA2 Apricot
3345 616452 Hunter Green Dark
3346 78866B Hunter Green
3347 809873 Yellow Green Medium
3348 E1F9BE Yellow Green Light
3350 C94F5B Dusty Rose Ultra Dark
3354 FFD6D1 Dusty Rose Light
3362 605F54 Pine Green Dark
3363 747F60 Pine Green Medium
3364 A1A787 Pine Green
3371 532510 Black Brown
3607 E74F86 Plum Light
3608 F798B6 Plum Very Light
3609 FFD6E5 Plum Ultra Light
3685 A1354F Mauve Dark
3687 CB4E61 Mauve
3688 FA9790 Mauve Medium
3689 FFD5D8 Mauve Light
3705 FF555B Melon Dark
3706 FF806D Melon Medium
3708 FED4DB Melon Light
3712 E6656B Salmon Medium
3713 FDE5D9 Salmon Very Light
3716 FFD3D4 Dusty Rose Very Light
3721 B84B4D Shell Pink Dark
3722 B85958 Shell Pink Medium
3726 C3767B Antique Mauve Dark
3727 FFC7C4 Antique Mauve Light
3731 D15D67 Dusty Rose Very Dark
3733 FF9A94 Dusty Rose
3740 9C7D85 Antique Violet Dark
3743 EBEBE7 Antique Violet Very L
3746 9566A2 Blue Violet Dark
3747 E6ECE8 Blue Violet Very Light
3750 0C5B6C Antique Blue Very Dark
3752 C2D1CE Antique Blue Very Light
3753 EDF7F7 Ant. Blue Ultra Very Light
3755 9EB0CE Baby Blue
3756 F8F8FC Baby Blue Ultra Very Light
3760 668E98 Wedgewood
3761 E3EAE6 Sky Blue Light
3765 188086 Peacock Blue Very Dark
3766 18656F Peacock Blue Light
3768 5C6E6C Grey Green Dark
3770 FFFAE0 Flesh Very Light
3772 AD533E Negro Flesh
3773 E78667 Sportsman Flesh Medium
3774 FFDCC1 Sportsman Flesh Very L
3776 DD6D5B Mahogony Light
3777 BF4024 Terra Cotta Very Dark
3778 ED7A64 Terra Cotta Light
3779 FFB198 Ter. Cotta Ultra Very L
3781 71472A Mocha Brown Dark
3782 CEAF90 Mocho Brown Light
3787 8B6D73 Brown Grey Dark
3790 8C756D Beige Grey Ultra Dark
3799 514C53 Pewter Grey Very Dark
3801 FF2C00 Dark Melon Very
3802 0991A0 Antique Mauve Very Dark
3803 A10048 Mauve Dark
3804 F21879 Cyclamen Pink Dark
3805 FF2687 Cyclamen Pink
3806 F279AF Cyclamen Pink Light
3807 7759B3 Cornflower Bleu
3808 006B6B Turquoise Ultra Very Dark
3809 009999 Turquoise Very Dark
3810 00BFBF Turquoise Dark
3811 CCFFFF Turquoise Very Light
3812 53A682 Seagreen Very Dark
3813 C3D9CF Bleu Green Light
3814 468C6E Aquamarine
3815 628C7A Celadon Green Dark
3816 8FBFAB Celadon Green
3817 B6F2D8 Celadon Green Light
3818 006B3D Emarald Green Ultra Very Dark
3819 CEF407 Moss Green Light
3820 FFF280 Straw Dark
3821 FFEA33 Straw
3822 FFF280 Straw Light
3823 FFFACC Pale Yellow Ultra
3824 FFC68C Apricot Light
3825 FFD3A6 Pale Pumpkin
3826 BF7830 Golden Brown
3827 FFCC80 Pale Golden Brown
3828 BF9D69 Hazelnut Brown
3829 CCA366 Old Gold Very Dark
3830 B35212 Terra Cotta
3831 E60066 Raspberry Dark
3832 CC3377 Raspberry Medium
3833 FF8CBF Raspberry Light
3834 8A458A Grape Dark
3835 A653A6 Grape Medium
3836 CCA3CC Grape Light
3837 990099 Lavender Ultra Dark
3838 8060BF Lavender Bleu Dark
3839 697FBF Lavender Bleu Medium
3840 CFD4E6 Lavender Bleu Light
3841 DCE5FA Pale Baby Bleu
3842 0066B3 Wedgwood Dark
3843 4D79FF Electric Bleu
3844 17ADE6 Turquoise Dark Bright
3845 2EB3E6 Turquoise Medium Bright
3846 80DCFF Turquoise Light Bright
3847 0B7373 Teal Green Dark
3848 009999 Teal Green Medium
3849 6EADAC Teal Green Light
3850 0E8C56 Green Dark Bright
3851 68C7A0 Green Light Bright
3852 FFD600 Straw Very Dark
3853 FFA50D Autumn Gold Dark
3854 FFB569 Autumn Gold Medium
3855 FFECBF Autumn Gold Light
3856 FFE2BF Mahogany Ultra Very Light
3857 994D00 Rosewood Dark
3858 A66019 Rosewood Medium
3859 D98D41 Rosewood Light
3860 A67A3A Cocoa
3861 A6815B Cocao Light
3862 A66829 Mocha Beige Dark
3863 BF864D Mocha Beige Medium
3864 D9AE82 Mocha Beige Light
3865 FFFFF2 Winter White
3866 F5F0DB Mocha Brown Ultra Very Light
777 8A373B Raspberry Very Dark
151 F2BCC5 Dusty Rose Very Light
150 9F3845 Dusty Rose Ultra Very Dark
152 CFA296 Shell Pink Medium Light
153 DEBCD9 Violet Very Light
154 4D2E3D Grape Very Dark
156 8B9AC5 Blue Violet Medium Light
155 908BC3 Blue Violet Medium Dark
157 ABC2DE Cornflower Blue Very Light
158 465082 Cornflower Blue Medium V
162 BDDBE6 Blue Ultra Very Light
803 2C496F Baby Blue Ultra Very Dark
505 418253 Jade
163 569571 Celadon Green Medium
164 9FCC8D Forestgreen Light
165 DAD878 MOSS Green Very Light
166 BFBB20 Moss Green Medium Light
167 9F8447 Yellowbeige Very Dark
728 ECBF3C Topaz
967 F3C8B6 Apricot Very Light
3771 E8B58F Terra Cotta Ultra Very Light
779 6D5748 Cocoa Dark
1 FFFFFF White
159 A7B4CD Gray Blue Light
160 8290AE Gray Blue Medium
161 667594 Gray Blue
168 B4C3C1 Pewter Very Light
169 8B9A94 Pewter Light
5200 FFFFFF Snow White(B5200)
''',
}
