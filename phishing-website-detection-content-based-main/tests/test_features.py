"""特征规范测试：img/image 口径、维度与顺序、历史数据修复。"""

import pandas as pd
import pytest
from bs4 import BeautifulSoup

import features
from feature_spec import (ALL_FEATURE_NAMES, CONTENT_FEATURE_NAMES,
                          assert_schema, build_feature_frame, repair_legacy_features)


def test_img_and_image_tags_are_consistent():
    soup = BeautifulSoup('<html><body><img src="a.png"><image src="b.png"></body></html>',
                         "html.parser")
    assert features.has_image(soup) == 1
    assert features.number_of_img(soup) == 2
    assert features.number_of_images(soup) >= 2


def test_no_image_tags():
    soup = BeautifulSoup('<html><body><p>hi</p></body></html>', "html.parser")
    assert features.has_image(soup) == 0
    assert features.number_of_img(soup) == 0


def test_content_vector_length_and_order():
    soup = BeautifulSoup('<html><title>t</title><body><form></form></body></html>', "html.parser")
    frame = build_feature_frame(soup, "https://example.com/a")
    assert list(frame.columns) == ALL_FEATURE_NAMES
    assert len(ALL_FEATURE_NAMES) == 67


def test_assert_schema_rejects_wrong_order():
    with pytest.raises(AssertionError):
        assert_schema(list(reversed(ALL_FEATURE_NAMES)))


def test_repair_legacy_image_features():
    df = pd.DataFrame({"number_of_img": [0, 3, 5], "has_image": [0, 0, 0],
                       "number_of_images": [0, 0, 0]})
    fixed = repair_legacy_features(df)
    assert list(fixed["has_image"]) == [0, 1, 1]
    assert list(fixed["number_of_images"]) == [0, 3, 5]
