import os
from pathlib import Path
import subprocess
import pytest


@pytest.mark.skipif(os.name != "posix", reason="Native Linux compiler required")
def test_fade_gain_boundaries_unity_middle_and_phase(tmp_path):
    source = tmp_path / "fade.cpp"
    source.write_text(r'''
#include "transitions.h"
#include <cassert>
#include <climits>
int main() {
    assert(loop_fade_gain(100,100,1100,240)==0);
    assert(loop_fade_gain(1099,100,1100,240)==0);
    assert(loop_fade_gain(600,100,1100,240)==1);
    assert(loop_fade_gain(100,100,1100,0)==1);
    for (uint64_t i=100;i<1100;++i) {
        double g=loop_fade_gain(i,100,1100,240);
        assert(g>=0 && g<=1);
        assert(transition_sample(1000,2000,g)==-transition_sample(-1000,-2000,g));
    }
    assert(transition_sample(INT_MAX,INT_MIN,0)==INT_MAX);
    assert(transition_sample(INT_MAX,INT_MIN,1)==INT_MIN);
    assert(transition_sample(1000,-1000,.5)==0);
}
''')
    executable = tmp_path / "fade"
    subprocess.run(["g++", "-std=c++17", "-I", str(Path("engine").absolute()), str(source), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)
