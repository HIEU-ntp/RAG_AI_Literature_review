import { useState, useEffect } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { useNavigate } from 'react-router-dom';

export default function VerifyEmail() {
  const { user, resendVerificationEmail, error: authError } = useAuth();
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [resendCountdown, setResendCountdown] = useState(0);
  const pendingEmail = localStorage.getItem('pendingVerificationEmail') || '';
  const navigate = useNavigate();

  useEffect(() => {
    if (user?.emailVerified) {
      navigate('/dashboard');
    }
  }, [user, navigate]);

  useEffect(() => {
    if (resendCountdown > 0) {
      const timer = setTimeout(() => setResendCountdown(resendCountdown - 1), 1000);
      return () => clearTimeout(timer);
    }
  }, [resendCountdown]);

  const handleResendEmail = async () => {
    setError('');
    setMessage('');
    setLoading(true);

    try {
      await resendVerificationEmail();
      setMessage('Verification email sent! Check your inbox.');
      setResendCountdown(60);
    } catch (err) {
      setError(err.message || 'Failed to resend verification email');
    } finally {
      setLoading(false);
    }
  };

  const handleReload = async () => {
    try {
      if (!user) {
        setError('Please sign in again after verifying your email.');
        return;
      }

      await user.reload();
      if (user.emailVerified) {
        setMessage('Email verified! Redirecting to dashboard...');
        setTimeout(() => {
          navigate('/dashboard');
        }, 2000);
      } else {
        setError('Email not verified yet. Please check your inbox.');
      }
    } catch (err) {
      setError('Failed to check verification status');
    }
  };

  return (
    <div className="auth-container">
      <div className="auth-box">
        <h1>Verify Your Email</h1>
        
        {error && <div className="error-message">{error}</div>}
        {authError && <div className="error-message">{authError}</div>}
        {message && <div className="success-message">{message}</div>}

        <div className="verify-content">
          <p>A verification link has been sent to:</p>
          <p className="email-highlight"><strong>{user?.email || pendingEmail || 'your email address'}</strong></p>
          
          <p>Please click the link in your email to verify your account.</p>
          {!user && <p>After verifying, return to the login page to access the app.</p>}
          
          <div className="verify-actions">
            {user && (
              <button onClick={handleReload} className="primary-btn">
                I've Verified My Email
              </button>
            )}

            {user ? (
              <button 
                onClick={handleResendEmail} 
                disabled={loading || resendCountdown > 0}
                className="secondary-btn"
              >
                {resendCountdown > 0
                  ? `Resend in ${resendCountdown}s`
                  : 'Resend Verification Email'}
              </button>
            ) : (
              <button onClick={() => navigate('/login')} className="secondary-btn">
                Go to Login
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
