import { useState } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { Link } from 'react-router-dom';

export default function Register() {
  const { register, error: authError } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [registered, setRegistered] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    if (password !== confirmPassword) {
      setError('Passwords do not match');
      setLoading(false);
      return;
    }

    if (password.length < 6) {
      setError('Password must be at least 6 characters');
      setLoading(false);
      return;
    }

    try {
      await register(email, password, fullName);
      localStorage.setItem('pendingVerificationEmail', email);
      setRegistered(true);
    } catch (err) {
      setError(err.message || 'Failed to register');
    } finally {
      setLoading(false);
    }
  };

  if (registered) {
    return (
      <div className="research-app">
        <div className="research-shell">
          <header className="research-header">
            <div>
              <p className="research-eyebrow">Research Discovery Workspace</p>
              <h1>Account Created</h1>
            </div>
          </header>

          <nav className="research-nav">
            <span className="button button-nav">Home</span>
            <span className="button button-nav">Topics</span>
            <span className="button button-nav">Research</span>
            <span className="button button-nav">Reviews</span>
          </nav>

          <div className="hero-layout">
            <div className="hero-grid">
              <section className="hero-left">
                <div>
                  <p className="hero-kicker">Almost There</p>
                  <h2 className="hero-title">Verify Email</h2>
                  <p className="hero-copy">
                    We've sent a verification email to your inbox. Please check your email and click the verification link to activate your account.
                  </p>
                </div>
              </section>

              <section className="hero-right">
                <div className="panel">
                  <div className="panel-tight" style={{ textAlign: 'center' }}>
                    <div className="panel-heading">
                      <h2>Check Your Email</h2>
                    </div>
                    <p style={{ color: '#607473', marginBottom: '16px' }}>
                      We sent a verification link to:<br />
                      <strong style={{ color: '#183f3e' }}>{email}</strong>
                    </p>
                    <p className="muted-line">
                      Click the link in the email to verify your account.
                    </p>
                    <p style={{ marginTop: '16px' }}>
                      <Link to="/login" className="link">Go to Login</Link>
                    </p>
                  </div>
                </div>
              </section>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="research-app">
      <div className="research-shell">
        <header className="research-header">
          <div>
            <p className="research-eyebrow">Research Discovery Workspace</p>
            <h1>Create Account</h1>
          </div>
          <div className="research-header-actions">
            <span className="research-user">Join us today</span>
          </div>
        </header>

        <nav className="research-nav">
          <span className="button button-nav active">Home</span>
          <span className="button button-nav">Topics</span>
          <span className="button button-nav">Research</span>
          <span className="button button-nav">Reviews</span>
        </nav>

        <div className="hero-layout">
          <div className="hero-grid">
            <section className="hero-left">
              <div>
                <p className="hero-kicker">Get Started</p>
                <h2 className="hero-title">Join Us</h2>
                <p className="hero-copy">
                  Create an account to start discovering academic papers, building topics, and generating literature reviews.
                </p>
              </div>
              <div className="hero-actions">
                <span className="button button-secondary">Free to Start</span>
                <span className="button button-secondary">No Credit Card</span>
              </div>
            </section>

            <section className="hero-right">
              <div className="panel">
                <div className="panel-tight">
                  <div className="panel-heading">
                    <h2>Sign Up</h2>
                  </div>
                  
                  {error && <div className="alert alert-error">{error}</div>}
                  {authError && <div className="alert alert-error">{authError}</div>}

                  <form onSubmit={handleSubmit}>
                    <div className="form-stack">
                      <label className="field">
                        <span style={{ display: 'block', marginBottom: '6px', color: '#607473', fontSize: '13px' }}>Full Name</span>
                        <input
                          type="text"
                          value={fullName}
                          onChange={(e) => setFullName(e.target.value)}
                          required
                          placeholder="Your full name"
                          className="field"
                          style={{ marginBottom: '0' }}
                        />
                      </label>

                      <label className="field">
                        <span style={{ display: 'block', marginBottom: '6px', color: '#607473', fontSize: '13px' }}>Email</span>
                        <input
                          type="email"
                          value={email}
                          onChange={(e) => setEmail(e.target.value)}
                          required
                          placeholder="you@example.com"
                          className="field"
                          style={{ marginBottom: '0' }}
                        />
                      </label>

                      <label className="field">
                        <span style={{ display: 'block', marginBottom: '6px', color: '#607473', fontSize: '13px' }}>Password</span>
                        <input
                          type="password"
                          value={password}
                          onChange={(e) => setPassword(e.target.value)}
                          required
                          placeholder="At least 6 characters"
                          className="field"
                          style={{ marginBottom: '0' }}
                        />
                      </label>

                      <label className="field">
                        <span style={{ display: 'block', marginBottom: '6px', color: '#607473', fontSize: '13px' }}>Confirm Password</span>
                        <input
                          type="password"
                          value={confirmPassword}
                          onChange={(e) => setConfirmPassword(e.target.value)}
                          required
                          placeholder="Re-enter password"
                          className="field"
                          style={{ marginBottom: '0' }}
                        />
                      </label>

                      <button type="submit" className="button button-primary" disabled={loading}>
                        {loading ? 'Creating account...' : 'Create Account'}
                      </button>
                    </div>
                  </form>

                  <p style={{ marginTop: '16px', textAlign: 'center', color: '#607473', fontSize: '14px' }}>
                    Already have an account? <Link to="/login" className="link">Sign in</Link>
                  </p>
                </div>
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}