using System;
using System.Threading.Tasks;
using OpenUtau.Api;
using OpenUtau.Core.G2p;
using Xunit;

namespace OpenUtau.Test {
    public class AutomationAndSanskritTest {
        [Fact]
        public void PhonemizerRunner_WaitFinish_DoesNotDeadlockWhenIdle() {
            using var runner = new PhonemizerRunner(TaskScheduler.Default);
            // Allow PhonemizerLoop thread to enter blocking Take() state
            System.Threading.Thread.Sleep(50);
            var waitTask = Task.Run(() => runner.WaitFinish());
            Assert.True(waitTask.Wait(TimeSpan.FromSeconds(5)), "PhonemizerRunner.WaitFinish() deadlocked while idle.");
        }

        [Theory]
        [InlineData("श्री", "sh r ii")]
        [InlineData("गुरु", "g u r u")]
        [InlineData("चरन", "ch a r a n a")]
        [InlineData("सरोज", "s a r o j a")]
        [InlineData("ॐ", "o m")]
        [InlineData("अँ", "aN")]
        [InlineData("इँ", "iN")]
        [InlineData("ज्ञान", "g y aa n a")]
        [InlineData("क्षमा", "k Sh a m aa")]
        [InlineData("हनुमान", "h a n u m aa n a")]
        public void SanskritG2p_ConvertsDevanagariAccurately(string word, string expectedPhones) {
            var g2p = new SanskritG2p();
            var result = g2p.Query(word);
            Assert.NotNull(result);
            Assert.Equal(expectedPhones, string.Join(" ", result));
        }
    }
}
